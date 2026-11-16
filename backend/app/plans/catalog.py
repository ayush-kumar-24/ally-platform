"""The plan catalog -- one source of truth for what each tier includes.

Everything that differs between the tiers is declared here: price,
credits, the weekly token ceiling, the feature set and the free-call allowance.
Nothing else in the codebase should hard-code a tier's limits; it should ask this
module. That is what stops the pricing page, the backend gate and the admin panel
drifting apart and telling a founder three different things.

The numbers
-----------
The ceiling is WEEKLY, not daily: a founder may spend the whole week's allowance
in one sitting. That is the point of it -- diagnosing a business is bursty work,
and a daily ceiling cut people off mid-thought on the one evening they had time
for it, then expired the unused allowance overnight.

    Free     1,431 credits (once)   56,000 chat + 53,900 planning tokens/week
    Plus       110 credits/month    25,000 tokens/week
    Pro        260 credits/month    60,000 tokens/week

Reachability is murkier under a weekly ceiling than it was under a daily one,
and the honest statement is that WHICH LIMIT BINDS DEPENDS ON THE MONTH. Resets
land on Mondays, so a calendar month contains four of them or five:

    Plus   4 resets -> 100,000 tokens = 100 credits (the ceiling binds)
           5 resets -> 125,000 tokens = 125 credits (credits bind, 110)
    Pro    4 resets -> 240,000 tokens = 240 credits (the ceiling binds)
           5 resets -> 300,000 tokens = 300 credits (credits bind, 260)

`reachable_monthly_tokens` reports the five-reset figure deliberately: the
credit grant has to be sized against the most a founder could possibly spend,
not the least. In a four-reset month some credits go unspent, which is the
ordinary direction for an allowance to miss in -- the reverse, a founder with
credits left and a meter that refuses them, is the one that generates a refund
request.

Free is currently sized for the TESTING PHASE, not for a public free tier. Its
weekly numbers are the old daily ones x7, so a tester's week is unchanged. Both
collapse to zero when PUBLIC_LAUNCH is on: at launch Free is knowledge base and
one diagnosis, and chat is what the paid tiers are for. The measured
per-operation costs it is built from:

    diagnosis   18,900 in + 5,500 out = 24,400   unmetered, lifetime cap of 1
    chat         2,000 in +   400 out =  2,400   x 500 messages = 1,200,000

Chat and planning meter SEPARATELY -- they are different features and exhausting
one must not disable the other. That is what the `source` dimension on
daily_token_usage is for. The rows stay daily even though the budget is weekly:
the ceiling is a sum over the week's rows, which is what keeps the admin panel
able to show the shape of a founder's week rather than one flat number.
Planning's counter reads zero today: adding a task is deterministic (no model
call) and the task list Ally sees in chat is already inside chat's own input.
The budget exists so reminder/notification LLM work has somewhere to land
without a schema change.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.core.config import settings

#: How many LLM tokens one credit represents. Round and explainable on an invoice.
TOKENS_PER_CREDIT = 1_000

#: Metered features. Each keeps its own counter (the `source` dimension on
#: daily_token_usage), so chat running out cannot disable planning. Diagnosis is
#: deliberately not here -- it is unmetered and capped by count instead.
SOURCE_CHAT = "chat"
SOURCE_PLANNING = "planning"

#: Price of one 30-minute discovery call. Flat, on every plan, however many you
#: book.
#:
#: No tier includes a free call, so this is not an overflow price for founders
#: who have used an allowance up -- it is simply what a call costs. There is no
#: cap on how many a founder may request; the limit is the team's own
#: availability, which the slot list already reflects.
#:
#: Raised from 199 to 300 on 2026-09-05. The two were previously the same number
#: as the entry plan, which was its own problem: a founder who had heard "Rs 199"
#: had no way to know whether they were buying a month of Ally or a single call.
#: They are now plainly different things at plainly different prices.
#:
#: The duration this buys is settings.DISCOVERY_CALL_DURATION_MINUTES (30). If
#: that ever changes, this number should be revisited with it -- and so should
#: help answers 143 to 149, which quote both.
CALL_PRICE_INR = 300

#: BILLING CYCLE, settled by the team 2026-09-06 and now half modelled here.
#:
#: `price_inr` on every tier below is a monthly figure. Two of the three plans
#: are genuinely monthly -- Plus and Pro renew until cancelled, and pay for
#: twelve months and you get two free. Starter is not: Rs 199 is paid ONCE and
#: buys a single month, with no renewal.
#:
#: The non-renewing tier IS modelled: `one_time` below carries it, the plans API
#: returns it, the billing page reads it rather than printing "/mo" over a
#: single charge, and a captured payment writes `billing_cycle='one_time'` with
#: no expiry instead of stamping every purchase as monthly. Checkout itself is
#: wired (app/payments/), and it creates a single auto-captured order per
#: purchase rather than a Razorpay subscription mandate -- so nothing recurring
#: is created for Starter, or for anything else.
#:
#: STILL MISSING: the annual option. Plus and Pro are meant to be buyable at ten
#: months' price for twelve, and there is no annual tier, no annual price field
#: and no way to select one -- so today "two months free" lives only in the help
#: answers and on the plans page. The subscriptions table already accepts
#: `billing_cycle='annual'`; nothing writes it.
#:
#: GST is included in every price shown. Prices are inclusive, not exclusive.

#: How far ahead a founder can see bookable slots, by whether they hold
#: Feature.PRIORITY_CALL. Pro sees the grid from tomorrow; everyone else waits
#: two more days, so the Rs 999 tier gets first pick of every slot rather than a
#: separate pool of them. Expressed as lead time and not as reserved slots on
#: purpose: reserving would leave the calendar empty when no Pro founder books,
#: while a lead only ever changes WHO books a slot first.
PRIORITY_CALL_LEAD_DAYS = 1
STANDARD_CALL_LEAD_DAYS = 3

#: Call length lives in settings.DISCOVERY_CALL_DURATION_MINUTES, which is what
#: the calendar service and the booking path both read. Not duplicated here --
#: two constants for one number is how they end up disagreeing.

#: Price of a credit top-up pack (the Free tier's path once the trial ends).
TOPUP_PRICE_INR = 300
TOPUP_CREDITS = 120


class PlanTier(str, Enum):
    """Internal tier ids. Deliberately NOT the founder-facing names -- those live
    in `Plan.name` and change with marketing. Renaming a member here means
    migrating every `founders.plan_type` row and the CHECK constraint on it, for
    no founder-visible benefit."""

    FREE = "free"
    BASIC = "basic"          # Rs 199 / month -- shown as "Starter"
    STARTER = "starter"      # Rs 499 / month -- shown as "Plus"
    PRO = "pro"              # Rs 999 / month


class Feature(str, Enum):
    """Everything a plan can gate. Checked server-side; the UI only mirrors it."""

    ALLY_CHAT = "ally_chat"
    DIAGNOSIS = "diagnosis"
    VOICE_DIAGNOSIS = "voice_diagnosis"
    VOICE_CHAT = "voice_chat"
    PLAN_YOUR_DAY = "plan_your_day"
    KNOW_MY_ENERGY = "know_my_energy"
    REPORTS = "reports"
    NEXT_STEPS = "next_steps"
    CALL_BOOKING = "call_booking"
    GOALS = "goals"
    VISION = "vision"
    RECOMMENDATIONS = "recommendations"
    KNOWLEDGE_CHAT = "knowledge_chat"
    EMAIL_NOTIFICATIONS = "email_notifications"
    PRIORITY_CALL = "priority_call"


#: What every tier gets. This is the Rs 199 plan's ENTIRE surface: run the
#: adaptive diagnosis and read the Clarity Report it produces. Nothing else.
#:
#: Founder DNA and Business DNA are deliberately absent. They are not features a
#: plan can include or withhold -- they are sections of the report the diagnosis
#: writes (see reports/generator.py), so gating them separately would describe a
#: product we do not have.
#:
#: Call booking is here because booking is open to everyone and every call is
#: paid at CALL_PRICE_INR. It is sold beside the plans, not inside one.
_BASE = frozenset({
    Feature.DIAGNOSIS,
    Feature.VOICE_DIAGNOSIS,     # voice within the diagnosis itself
    Feature.REPORTS,
    Feature.CALL_BOOKING,
})

#: Added at Rs 499: the founder gets somewhere to work, and Ally answers.
#: Rs 199 buys an answer; this buys the place you act on it.
_WORKSPACE = frozenset({
    Feature.ALLY_CHAT,
    Feature.VOICE_CHAT,          # voice inside Ally Chat
    Feature.NEXT_STEPS,
    Feature.GOALS,
    Feature.PLAN_YOUR_DAY,
})

#: Added at Rs 999: Ally starts initiating. Everything here is Ally acting on
#: its own -- proposing the next moves rather than only showing them, reasoning
#: over the knowledge base, reaching into the founder's inbox, and jumping the
#: call queue.
_ADVISOR = frozenset({
    Feature.VISION,
    Feature.RECOMMENDATIONS,
    Feature.KNOWLEDGE_CHAT,
    Feature.EMAIL_NOTIFICATIONS,
    Feature.PRIORITY_CALL,
    Feature.KNOW_MY_ENERGY,
})


@dataclass(frozen=True)
class Plan:
    tier: PlanTier
    name: str
    #: What the founder actually pays.
    price_inr: int
    #: Granted every month and expiring at period end (the `monthly` credit bucket).
    monthly_credits: int
    #: Granted once at signup, into the `monthly` bucket with an expiry 30 days
    #: out and no renewal_date -- an allowance that lapses once and never returns.
    #: NOT the `bonus` bucket: settle() only ever expires `monthly`, so a grant
    #: written to `bonus` is permanent no matter what date is stamped on it.
    signup_credits: int
    weekly_token_limit: int
    free_calls_per_month: int
    features: frozenset[Feature]
    tagline: str
    #: Planning's own daily ceiling, metered separately from chat so exhausting
    #: one feature cannot disable the other. 0 = planning consumes no budget.
    planning_weekly_token_limit: int = 0
    #: Diagnoses a founder may ever COMPLETE, for the lifetime of the account --
    #: not a monthly allowance that renews. Diagnosis is unmetered by tokens on
    #: purpose (a founder must never hit a wall mid-assessment), so this count,
    #: not a token ceiling, is what bounds its cost. Only completed diagnoses
    #: count against it: an in-progress session a founder resumes is never
    #: blocked, and never counts, until it reaches a report. 0 = unlimited.
    diagnosis_lifetime_limit: int = 1
    #: List price, shown struck through next to `price_inr` on the pricing page.
    #: 0 means "no offer, show one price". Never set this equal to `price_inr` --
    #: a strikethrough that saves nothing is a false claim, and `has_offer` below
    #: is what the API and the pricing page read, not the raw number.
    mrp_inr: int = 0
    #: True when `price_inr` is charged ONCE, with nothing renewing -- Starter is
    #: a single diagnosis and the report it writes, not a month of service. Every
    #: surface that prints the price reads this rather than assuming "/mo": a
    #: one-time purchase labelled monthly is a false claim about what the founder
    #: will be charged next month, not a wording nit.
    one_time: bool = False

    @property
    def has_offer(self) -> bool:
        return self.mrp_inr > self.price_inr > 0

    @property
    def is_paid(self) -> bool:
        return self.price_inr > 0

    def weekly_limit_for(self, source: str) -> int:
        """The ceiling for one metered feature. Unknown sources fall back to the
        chat limit rather than to unlimited: a source added without a limit here
        must be constrained by something, and the wrong cap is recoverable in a
        way that no cap is not."""
        if source == SOURCE_PLANNING:
            return self.planning_weekly_token_limit
        return self.weekly_token_limit

    @property
    def reachable_monthly_tokens(self) -> int:
        """Most a founder could consume in a calendar month under the weekly
        ceilings, across every metered feature.

        FIVE, not 30/7. A calendar month can contain five Monday resets, so five
        full weekly allowances are reachable within one credit period even
        though 30/7 is only 4.29. Sizing the credit grant on the average would
        let a founder in a five-reset month run out of credits while their
        weekly meter still showed room -- two limits disagreeing, which is the
        failure the reachability invariant exists to prevent."""
        return (self.weekly_token_limit + self.planning_weekly_token_limit) * 5

    def includes(self, feature: Feature) -> bool:
        return feature in self.features


#: What Free carries WHILE WE ARE STILL TESTING.
#:
#: Nearly the whole product, and deliberately so: Vision, recommendations and the
#: knowledge base were ungated before paid tiers existed, so gating them now would
#: take away what our own testers are currently using. It stops short of voice
#: chat and Know My Energy (paid on purpose since before this change) and of
#: PRIORITY_CALL -- the one Rs 999 perk that is scarce rather than merely paid,
#: because a place ahead of paying founders in the call queue is taken from
#: someone.
#:
#: EMAIL_NOTIFICATIONS is here for the testing phase and has to leave with the
#: rest of this set. The team builds and tests on Free accounts, and a reminder
#: feature cannot be tested by people who never receive one -- the founder-facing
#: half of Plan Your Day's reminders IS the email. It was previously withheld on
#: the grounds that an inbox we send to costs us something real; during testing
#: the inbox is our own, and the alternative is shipping an email path nobody on
#: the team has ever seen arrive.
#:
#: This turns on EVERY email the notification system can send for Free founders,
#: not only task reminders -- notification_emails.py reads the same feature. At
#: PUBLIC_LAUNCH the whole set is replaced by _FREE_AT_LAUNCH (empty), so this
#: reverts on the launch toggle rather than needing to be remembered.
#:
#: Parenthesised deliberately: set `-` binds tighter than `|`, so without these
#: brackets the subtraction applies only to the frozenset beside it and
#: VOICE_CHAT survives from _WORKSPACE -- silently handing Free a paid feature.
_FREE_TESTING = (_BASE | _WORKSPACE | frozenset({
    Feature.VISION,
    Feature.RECOMMENDATIONS,
    Feature.KNOWLEDGE_CHAT,
    Feature.EMAIL_NOTIFICATIONS,
})) - frozenset({Feature.VOICE_CHAT})

#: What Free carries AT PUBLIC LAUNCH: the diagnosis, and not the report.
#:
#: Pay-to-reveal. A founder signs in, finishes onboarding and runs the whole
#: diagnosis without meeting a price -- the report is written the moment they
#: finish -- and pays at the point the report is ready to read. The value is
#: then already in front of them, which a price at the door could never show.
#:
#: REPORTS is the line, and it is the right one because it is what the Rs 199
#: plan sells: the diagnosis costs us a model run, the report is what the
#: founder buys. Everything above Rs 199 (_WORKSPACE, _ADVISOR) stays paid, so
#: "pay more for more" is the same tier ladder as before, just offered at the
#: report instead of before the diagnosis.
#:
#: The lifetime cap (`diagnosis_lifetime_limit=1`) still applies to Free, so
#: this is ONE free diagnosis, not unlimited model runs for anyone who signs
#: up. The report it writes waits behind the paywall until a plan with REPORTS
#: is bought; nothing is regenerated on payment.
#:
#: Every gate reads this through `Plan.includes`, so REPORTS, chat and the rest
#: are refused server-side for Free -- not merely hidden by the UI.
_FREE_AT_LAUNCH: frozenset[Feature] = frozenset({
    Feature.DIAGNOSIS,
    Feature.VOICE_DIAGNOSIS,
})

#: Settings, not a constant, so launch day is a deploy toggle rather than a
#: release. Read once at import: a plan catalog that changed shape mid-process
#: would gate two requests differently for the same founder.
_FREE_FEATURES = _FREE_AT_LAUNCH if settings.PUBLIC_LAUNCH else _FREE_TESTING

#: THE BUDGETS MOVE WITH THE FEATURES, and they have to be switched here
#: rather than written as plain numbers below, because they are not behind
#: PUBLIC_LAUNCH by themselves.
#:
#: Both meter surfaces _FREE_AT_LAUNCH does not grant -- the chat ceiling
#: meters ALLY_CHAT, the planning ceiling meters PLAN_YOUR_DAY, and Free at
#: launch carries neither. Left at their testing values they would be an
#: allowance for rooms the founder cannot enter: unreachable in practice, and
#: read by anyone auditing the plan as 15,700 tokens a day being handed to
#: every signup. Zero says the same thing the feature set says.
#:
#: The diagnosis is deliberately NOT affected. It is not metered by either
#: ceiling -- its only limit is `diagnosis_lifetime_limit=1` -- so the one free
#: run that pay-to-reveal depends on is untouched by this.
_FREE_SIGNUP_CREDITS = 0 if settings.PUBLIC_LAUNCH else 1_431
_FREE_WEEKLY_TOKENS = 0 if settings.PUBLIC_LAUNCH else 56_000
_FREE_PLANNING_WEEKLY_TOKENS = 0 if settings.PUBLIC_LAUNCH else 53_900
_FREE_TAGLINE = ("Your diagnosis is free. Unlock the report from Rs 199."
                 if settings.PUBLIC_LAUNCH
                 else "One month free. See what Ally finds.")


PLANS: dict[PlanTier, Plan] = {
    PlanTier.FREE: Plan(
        tier=PlanTier.FREE,
        name="Free",
        price_inr=0,
        monthly_credits=0,          # one-time grant instead -- see signup_credits
        # Testing-phase values; all three go to zero at PUBLIC_LAUNCH, because
        # they meter chat and planning and Free grants neither there. See the
        # constants above. The diagnosis is metered by none of them.
        signup_credits=_FREE_SIGNUP_CREDITS,          # 1,200 chat + 231 planning
        weekly_token_limit=_FREE_WEEKLY_TOKENS,       # 8,000/day x 7, unchanged in effect
        planning_weekly_token_limit=_FREE_PLANNING_WEEKLY_TOKENS,  # 7,700/day x 7
        free_calls_per_month=0,
        # Free out-grants Rs 499 on four features, and only for the testing
        # phase: Vision, recommendations and the knowledge base were ungated
        # before paid tiers existed, so gating them here would take away what
        # our own testers are currently using, and email notifications are how
        # the team sees the reminder path actually arrive. It stops short of
        # voice chat and Know My Energy (paid on purpose since before this
        # change) and of PRIORITY_CALL, the one Rs 999 perk that is scarce
        # rather than merely paid.
        # At public launch this becomes _FREE_AT_LAUNCH (diagnosis only, no
        # report), the same moment the credit ladder in the module docstring
        # has to be restored.
        # Parenthesised deliberately: set `-` binds tighter than `|`, so without
        # these brackets the subtraction applies only to the frozenset beside it
        # and VOICE_CHAT survives from _WORKSPACE -- silently handing Free a paid
        # feature.
        features=_FREE_FEATURES,
        tagline=_FREE_TAGLINE,
    ),
    PlanTier.BASIC: Plan(
        tier=PlanTier.BASIC,
        name="Starter",
        price_inr=199,
        mrp_inr=300,
        # Paid once for one diagnosis, not monthly: there is no recurring
        # service here to renew.
        one_time=True,
        # No chat, so no chat credits and no chat ceiling. The weekly limits
        # are zero rather than small: a founder on this tier never reaches a metered
        # surface, and a non-zero budget here would read as an allowance they
        # could spend somewhere.
        monthly_credits=0,
        signup_credits=0,
        weekly_token_limit=0,
        planning_weekly_token_limit=0,
        free_calls_per_month=0,
        features=_BASE,
        tagline="One adaptive diagnosis, and the Clarity Report it writes.",
    ),
    PlanTier.STARTER: Plan(
        tier=PlanTier.STARTER,
        name="Plus",
        price_inr=499,
        mrp_inr=600,
        # 110 and not 105: the ceiling is now 25,000 a week, and a calendar
        # month can hold five Monday resets, so 125,000 tokens are reachable.
        # 110 is the deliberate middle -- comfortably above any real month
        # (the heaviest founder on record runs ~44,000 a week on Pro) without
        # granting a fifth week nobody reaches. See reachable_monthly_tokens.
        monthly_credits=110,
        signup_credits=0,
        # 25,000, not 7 x 3,500 = 24,500. Rounded UP on purpose: moving a
        # founder from a daily to a weekly budget must never read as taking
        # something away, and 25,000 is a number they can hold in their head.
        weekly_token_limit=25_000,
        free_calls_per_month=0,
        features=_BASE | _WORKSPACE,
        tagline="For founders working on the business weekly.",
    ),
    PlanTier.PRO: Plan(
        tier=PlanTier.PRO,
        name="Pro",
        price_inr=999,
        mrp_inr=1_200,
        monthly_credits=260,
        signup_credits=0,
        # 60,000, not 7 x 8,000 = 56,000 -- rounded up for the same reason Plus is.
        weekly_token_limit=60_000,
        free_calls_per_month=0,
        # Know My Energy is declared here so the gate and the pricing page are
        # already correct; its founder-facing implementation is still to be built.
        features=_BASE | _WORKSPACE | _ADVISOR,
        tagline="Ally as your standing advisor.",
    ),
}

DEFAULT_TIER = PlanTier.FREE


def get_plan(tier: PlanTier | str | None) -> Plan:
    """Resolve a tier to its Plan. Unknown or missing values fall back to Free.

    Fails *closed* on purpose: an unrecognised `plan_type` in the database must
    grant the least, never the most. A typo should not hand someone the Pro tier.
    """
    if tier is None:
        return PLANS[DEFAULT_TIER]
    try:
        return PLANS[PlanTier(tier)]
    except (ValueError, KeyError):
        return PLANS[DEFAULT_TIER]


def all_plans() -> list[Plan]:
    """Every tier the system knows about, cheapest first.

    Includes Free, which is NOT sold -- use `sold_plans()` for anything a
    founder reads. Free still has to exist here: founders carry
    plan_type='free' today and `get_plan()` resolves unknown values to it, so
    removing the tier would strand them rather than stop offering it.
    """
    return [PLANS[t] for t in (PlanTier.FREE, PlanTier.BASIC,
                               PlanTier.STARTER, PlanTier.PRO)]


def sold_plans() -> list[Plan]:
    """The tiers actually on sale, in pricing-page order.

    Derived from `is_paid` rather than a second hand-maintained list: a tier
    that costs nothing cannot be sold, and a list would eventually disagree
    with the prices beside it.
    """
    return [p for p in all_plans() if p.is_paid]


def credits_for_tokens(tokens: int) -> int:
    """Credits a token count costs, rounded UP.

    Rounding up means a 1-token overflow costs a whole credit rather than being
    free. Rounding down would let many small requests consume tokens without ever
    debiting anything -- unlimited usage through the gaps.
    """
    if tokens <= 0:
        return 0
    return -(-tokens // TOKENS_PER_CREDIT)      # ceil division, no float rounding
