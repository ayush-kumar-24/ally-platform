# Industry questions only an operator can answer -- second pass

**What this is.** The list behind migration `b2f6d81c4e97`. It marks the questions
that a founder who sells a software, app or AI *product* in an industry could not
sensibly answer, because they presume the founder runs the operation: teaches
classes, runs a kitchen, has a fleet, a factory floor, guests, a gym.

**Why a second pass.** `b5d4e31a7c92` marked 76 questions, found by screening for
role and premises words. Teaching words were not on that list, so a real founder
with an AI career-guidance app for students was asked *"If you were unwell for two
weeks, would classes still run?"* and *"If you personally stopped teaching, how much
of the institute's income would you lose?"*. Only 2 Education questions had been
marked. This pass read all 3,120 industry questions, one at a time, against one
written rule (below), and found the rest.

**What it does NOT do.** Nothing is reworded or deleted. A founder who runs the
operation -- and every founder whose description says nothing either way -- is
asked every question exactly as before. The 76 earlier marks are kept as they are:
they were chosen for software sold *to* the trade, whose founders cannot answer them.

## The rule

Mark it when the subject is the trade's own operation: delivering the service in
person, the trade's premises and physical assets, the trade's own staff roles.
Keep it when it is equally true for a product company: customers and users, who
pays and pricing, regulation, content, quality, team in general, money, strategy.
**When unsure, keep** -- wrongly skipping a question silently shrinks a real
operator's diagnosis. A question about a *second* site is marked separately
(`requires_multiple_locations`).

Removed on review: S10-EDU-015/016/017 (sales counsellors -- edtech apps have them
too) and S01-RTL-007 (returning an online order in store -- retail software deals
with it too).

## Counts

| Industry | Operator-only | Second site |
|---|---|---|
| Agriculture & AgriTech | 3 | 0 |
| Automotive & Mobility | 18 | 0 |
| Beauty & Personal Care | 20 | 0 |
| Construction & Real Estate / PropTech | 11 | 0 |
| Consumer Electronics | 43 | 0 |
| E-commerce | 5 | 0 |
| Education & EdTech | 34 | 0 |
| Energy, CleanTech & Renewables | 36 | 0 |
| Fashion & Apparel | 37 | 0 |
| Food & Beverage / FoodTech | 16 | 9 |
| Healthcare & HealthTech / MedTech | 2 | 0 |
| Hospitality, Travel & Tourism | 20 | 10 |
| Industrial & Manufacturing | 70 | 0 |
| Legal & LegalTech | 13 | 0 |
| Logistics & Supply Chain | 24 | 1 |
| Non-Profit / Social Impact | 1 | 4 |
| Pharmaceuticals & Biotech | 4 | 2 |
| Retail | 34 | 11 |
| Sports, Fitness & Wellness | 53 | 6 |
| Telecommunications | 7 | 0 |
| Textiles | 59 | 1 |
| Transportation & Delivery | 50 | 1 |
| **Total** | **560** | **45** |

No marks in: BFSI / FinTech, Entertainment & Media, Gaming, Human Resources & HRTech, Import / Export & Trade, Marketing, Advertising & AdTech, Services & Consulting, Technology & SaaS.

## Operator-only (`requires_operating_role`)

### Agriculture & AgriTech

| Code | Question | Why |
|---|---|---|
| `S0-AGR-201-2` | Which do you find easier — growing the produce or selling it? Why? | Presumes founder grows the produce on a farm |
| `S0-AGR-202-1` | How much of your week goes to the field, and how much to running the business? | Time spent in the field presumes running farm operations |
| `S0-AGR-202-2` | When do you sit down to think about the business itself, rather than the daily farm work? | Refers to daily farm work the founder does |

### Automotive & Mobility

| Code | Question | Why |
|---|---|---|
| `S0-AUT-201-1` | What part of running this workshop have you never been taught? | Running this workshop presumes the founder runs a repair workshop. |
| `S0-AUT-202-1` | Who decides what you work on each day — you, or whoever happens to come in? | Walk-in customers coming into the workshop drive the day. |
| `S0-AUT-203-1` | Can anyone else here diagnose a fault, or only you? | Diagnosing vehicle faults is in-person repair service delivery. |
| `S0-AUT-203-2` | If you were away a week, what would happen to the jobs coming in? | Repair jobs coming in depend on founder's hands-on presence. |
| `S0-AUT-204-2` | Who checks a job is right before the customer collects it? | Checking repaired vehicle before customer collects it from workshop. |
| `S0-AUT-205-2` | Do you know what it costs you to do a small repair free of charge to keep a customer happy? | Doing free small repairs is workshop service delivery. |
| `S0-AUT-207-1` | What do you want this workshop to be in three years? | This workshop presumes the founder runs physical premises. |
| `S0-AUT-209-1` | Do you record what work was done on each vehicle? | Service records of work done on each vehicle in workshop. |
| `S0-AUT-209-2` | If your best mechanic left tomorrow, what knowledge would go with them? | Best mechanic is the trade's own staff role. |
| `S01-AUT-201-2` | How much of your day do you still spend doing hands-on repair and service work yourself? | Hands-on repair and service work is in-person delivery. |
| `S01-AUT-203-1` | Has anyone in your team been taught how you find out what is wrong with a vehicle? | Diagnosing what is wrong with vehicles is repair work. |
| `S01-AUT-203-2` | Do customers accept it when your staff, not you, tell them what is wrong with their vehicle? | Staff diagnosing customers' vehicles is workshop service delivery. |
| `S01-AUT-204-1` | Last time a vehicle went back to the customer with the work done wrong, whose job was it to catch it? | Vehicle returned with repair work done wrong. |
| `S01-AUT-206-1` | How do you know a mechanic is doing a good job? | Mechanics are the trade's own staff role. |
| `S01-AUT-209-1` | When a vehicle comes back, can you see what you did last time? | Vehicle service history at the workshop. |
| `S10-AUT-203-1` | What share of jobs does your team diagnose without you? | Diagnosing repair jobs is workshop service delivery. |
| `S10-AUT-203-2` | Are your common faults and checks written down? | Vehicle faults and checks are workshop diagnostic procedure. |
| `S10-AUT-209-2` | Could a new mechanic work from what is written here? | New mechanic is the trade's own staff role. |

### Beauty & Personal Care

| Code | Question | Why |
|---|---|---|
| `S0-BPC-201-1` | What part of running a salon have you never been taught? | Asks about running a salon, the trade's own premises |
| `S0-BPC-202-1` | How many hours a week do you spend running the salon rather than serving clients? | Running the salon versus serving clients in person |
| `S0-BPC-202-2` | If you stopped serving clients yourself, how much of your income would you lose? | Presumes founder personally serves salon clients |
| `S0-BPC-203-1` | If a regular asks for you and you are full, what happens? | Regular asking for founder's chair; in-person service capacity |
| `S0-BPC-203-2` | Is anyone trained to do your top service to your standard? | Training staff to perform the founder's in-person salon service |
| `S0-BPC-204-2` | Is there a routine for closing the salon at the end of the day, and who is responsible for it? | Closing routine for the physical salon premises |
| `S0-BPC-207-1` | What do you want this salon to be in three years? | Asks what "this salon" becomes; presumes owning a salon |
| `S0-BPC-208-1` | What do you want this salon to be known for, and do your bookings show that? | Salon reputation shown in chair bookings; presumes running salon |
| `S01-BPC-202-1` | Are there hours in your diary that clients cannot book? | Founder's own client booking diary; in-person service |
| `S01-BPC-203-1` | How many of your regulars have been served by someone else here? | Regulars served by other stylists in the salon |
| `S01-BPC-206-1` | How do you know a stylist is doing well? | Stylists are the trade's own staff role |
| `S01-BPC-206-2` | Does a client get the same result from any of your staff? | Consistency of in-person service across salon staff |
| `S01-BPC-207-2` | Which number tells you the salon is improving? | Metric for "the salon"; presumes owning a salon |
| `S01-BPC-209-1` | If a client's usual stylist is away, what does the replacement work from? | Covering for client's usual stylist |
| `S10-BPC-202-1` | What does the salon earn in the hours you are not on the chair? | Salon earnings when founder is off the chair |
| `S10-BPC-203-1` | What share of clients book the salon rather than a person? | Clients booking salon versus individual stylist |
| `S10-BPC-205-1` | How often are you pulled off the chair for a decision? | Pulled off the chair; founder serves clients |
| `S10-BPC-206-1` | How many stylists left this year and why? | Stylist turnover; trade's own staff |
| `S10-BPC-206-2` | Is there a progression path for a junior stylist? | Junior stylist progression; trade's own staff |
| `S10-BPC-209-2` | What happens to a client's history when a stylist leaves? | Client history when a stylist leaves |

### Construction & Real Estate / PropTech

| Code | Question | Why |
|---|---|---|
| `S0-PRP-202-1` | How many days a week are you on site? | Days founder spends on construction site |
| `S0-PRP-203-1` | If you were unreachable for a week, what would happen on site? | What happens on site without founder |
| `S0-PRP-203-2` | Does anyone else have authority to instruct contractors? | Instructing contractors on site; construction operation |
| `S0-PRP-204-1` | Who is responsible for whether the site is on schedule? | Site schedule responsibility; physical construction operation |
| `S0-PRP-204-2` | Who orders materials, and is it always the same person? | Ordering construction materials for site |
| `S0-PRP-205-1` | Can anyone on site approve a small change to the planned work (a variation) without you? | On-site approval of construction variations |
| `S0-PRP-205-2` | Do you know what a day of site delay costs you? | Cost of a day of site delay |
| `S0-PRP-206-1` | When you last brought site staff on, how did you check their skill? | Checking skill of site staff |
| `S01-PRP-206-1` | How do you know a site person is doing a good job? | Assessing site staff performance |
| `S01-PRP-206-2` | Do you keep any workers employed in the gap between one project and the next? | Keeping construction workers employed between projects |
| `S10-PRP-202-2` | Which site tasks could a supervisor take over from you completely? | Site tasks handed to a supervisor |

### Consumer Electronics

| Code | Question | Why |
|---|---|---|
| `S0-CEL-006` | Do you have any idea what it would cost to make just one real working unit? | Cost to build a physical working unit; hardware manufacturing only |
| `S0-CEL-007` | Do you know roughly what the main parts inside your product cost? | Physical component costs inside a manufactured device |
| `S0-CEL-009` | Apart from the parts, have you counted packaging, moulds, testing and shipping in your cost? | Packaging, moulds, testing, shipping of physical units |
| `S0-CEL-011` | Do you know how long it takes and what it costs to make or change a mould or tool? | Moulds and tooling are factory assets |
| `S0-CEL-305-1` | Can anyone besides you approve a replacement unit? | Approving a physical replacement unit |
| `S0-CEL-305-2` | Do you know what one replacement costs you? | Cost of a physical replacement unit |
| `S0-CEL-306-1` | When you last hired a technician, how did you check their skill? | Hiring repair technicians, a trade staff role |
| `S0-CEL-306-2` | Is there a written standard for how your common repairs should be done? | Written standard for physical repair work |
| `S0-CEL-309-1` | Do you record which component failed on each repair? | Recording failed components per hardware repair |
| `S0-CEL-309-2` | If your best technician left, what would you lose? | Depends on running a repair technician team |
| `S01-CEL-001` | Could a factory actually make your current design, or does it only work because you built it by hand? | Factory manufacturability of hardware design |
| `S01-CEL-002` | Are the parts in your prototype ones you can buy in large quantities, or only in ones and twos? | Buying physical prototype parts in volume |
| `S01-CEL-003` | Has a manufacturer actually looked at your design and told you what needs to change? | Manufacturer review of hardware design |
| `S01-CEL-004` | Do you think production is just your prototype made in bigger numbers, or a different design job? | Moving hardware prototype into production |
| `S01-CEL-005` | Do you have proper production drawings or files, or only the hand built sample? | Production drawings for hand-built hardware sample |
| `S01-CEL-011` | Do you have a confirmed supplier for your key parts, or just prices you found online? | Supplier for physical key parts |
| `S01-CEL-012` | What is the smallest quantity you would have to order for your main components? | Minimum order quantity for components |
| `S01-CEL-013` | How long would it take for your key parts to arrive after you place an order? | Lead time for physical parts |
| `S01-CEL-016` | Is your cost per unit based on buying a few pieces, or on a real production order? | Unit cost at production order volumes |
| `S01-CEL-017` | Have you got a written factory quote at 500 or 1000 units? | Factory quote for 500-1000 units |
| `S01-CEL-018` | Does your cost include what it takes to assemble the product, not just the parts? | Assembly cost of physical product |
| `S01-CEL-306-1` | Who checks a repair before it goes back to the customer? | Checking physical repairs before return |
| `S01-CEL-306-2` | How do you know a technician is doing good work? | Judging repair technicians' work |
| `S01-CEL-309-1` | Which component fails most often, and how do you know? | Which hardware component fails most |
| `S10-CEL-002` | Are parts checked when they arrive, or do they go straight into production? | Incoming parts inspection before production |
| `S10-CEL-004` | Does every production batch come out the same, or does quality depend on the run? | Production batch consistency |
| `S10-CEL-006` | If a customer in a city you do not cover needs a repair, what actually happens? | Physical repair service coverage by city |
| `S10-CEL-007` | Do you hold spare parts, or does a repair mean replacing the whole unit? | Holding spare parts for repairs |
| `S10-CEL-008` | What does it cost you every time you replace a unit instead of repairing it? | Cost of replacing versus repairing units |
| `S10-CEL-009` | How long do you tell a customer a repair will take, and do you measure whether you hit it? | Physical repair turnaround times |
| `S10-CEL-011` | How much cash is sitting in stock right now, and how long has it been there? | Cash sitting in physical stock |
| `S10-CEL-012` | Do you review how old your stock is, or only how much of it there is? | Ageing of physical stock |
| `S10-CEL-013` | What happens to your product if a key component goes end of life? | Hardware component end of life |
| `S10-CEL-014` | Are your order quantities based on actual sales so far, or on what you hope to sell? | Stock order quantities |
| `S10-CEL-015` | When you launched your newest model, was the old stock already cleared? | Clearing old model stock |
| `S10-CEL-020` | If the place that makes your product stopped tomorrow, how long before you could produce anywhere else? | Factory making your product stopping |
| `S10-CEL-021` | Have you ever trial produced with a second factory, or only talked about it? | Trial production with second factory |
| `S10-CEL-022` | Do all your key parts come from the same region, or are they spread out? | Geographic sourcing of physical parts |
| `S10-CEL-023` | How many weeks could you keep selling if supply stopped today? | Selling weeks left from stock if supply stops |
| `S10-CEL-306-1` | How often do the same faults come back after repair (repeat-failure rate), and can you trace those repeat faults? | Repeat faults after physical repair |
| `S10-CEL-306-2` | Why did your last few technicians leave? | Repair technician attrition |
| `S10-CEL-308-1` | How much has your range of models cost you in stock and spare parts? | Stock and spare parts cost of model range |
| `S10-CEL-309-2` | Could a new technician do the work using only what you have written down? | Repair technician documentation |

### E-commerce

| Code | Question | Why |
|---|---|---|
| `S01-ECM-016` | Which of your products are sitting unsold, and how much money is stuck in them? | Unsold physical stock presumes holding inventory |
| `S01-ECM-017` | How often does your best selling product go out of stock? | Stock-outs presume holding physical inventory |
| `S01-ECM-018` | When you reorder stock, is it based on actual sales numbers or on a feeling? | Reordering stock presumes holding physical inventory |
| `S10-ECM-001` | Is your packing process written down, or does everyone do it their own way? | Packing process presumes physical order fulfilment |
| `S10-ECM-018` | How much cash and space is taken up by products that barely sell? | Space taken by slow products presumes warehouse inventory |

### Education & EdTech

| Code | Question | Why |
|---|---|---|
| `S0-EDU-301-1` | What part of running your institute have you never been taught? | Running your institute presumes the founder runs a coaching institute. |
| `S0-EDU-301-2` | Did your last batch make money? How do you know? | Batch profitability presumes running taught batches. |
| `S0-EDU-302-1` | How many hours a week do you spend running the institute rather than teaching? | Running the institute versus teaching presumes in-person teaching. |
| `S0-EDU-302-2` | If you personally stopped teaching, how much of the institute's income would you lose? | Founder personally teaching and institute income. |
| `S0-EDU-303-1` | If a parent asks for your class and it is full, what happens? | Full class capacity presumes physical taught classes. |
| `S0-EDU-303-2` | Is anyone trained to teach your course to your standard? | Training others to teach the course is teaching staff. |
| `S0-EDU-304-2` | Who follows up when a student misses classes? | Students missing classes presumes taught classes. |
| `S0-EDU-306-1` | When you last hired a teacher, did you watch them teach? | Hiring teachers and watching them teach. |
| `S0-EDU-307-1` | What do you want this institute to be in three years? | This institute presumes running a coaching institute. |
| `S0-EDU-309-2` | If your best teacher left tomorrow, what would you lose? | Best teacher is the trade's own staff role. |
| `S01-EDU-011` | What happens at the end of a demo class? | Demo classes are in-person teaching delivery. |
| `S01-EDU-012` | If you were unwell for two weeks, would classes still run? | Classes running without founder presumes founder teaches. |
| `S01-EDU-015` | Has anyone else been trained to teach your programme? | Training others to teach the programme is teaching staff. |
| `S01-EDU-302-1` | Are there hours in your week that cannot be filled with classes? | Week filled with classes presumes founder teaches classes. |
| `S01-EDU-303-1` | How many of your batches are taught by someone other than you? | Batches taught by someone else presumes taught batches. |
| `S01-EDU-306-1` | Who sits in on classes to check quality? | Sitting in on classes presumes taught classes. |
| `S01-EDU-306-2` | Does student experience change depending on the teacher? | Experience varying by teacher presumes teaching staff. |
| `S01-EDU-307-1` | Is your plan written where your teachers can see it? | Teachers as audience presumes teaching staff. |
| `S01-EDU-307-2` | Which number tells you the institute is improving? | The institute presumes running a coaching institute. |
| `S10-EDU-001` | Does a learner get the same quality whichever teacher they are assigned? | Quality varying by assigned teacher presumes teaching staff. |
| `S10-EDU-002` | When did you last sit in on one of your teachers classes? | Sitting in on teachers' classes. |
| `S10-EDU-003` | How do you know if one of your teachers is underperforming? | Teacher underperformance presumes teaching staff. |
| `S10-EDU-004` | What does a new teacher go through before their first class? | New teacher's first class presumes teaching staff. |
| `S10-EDU-005` | Would two learners in different batches describe the same experience? | Experience across batches presumes taught batches. |
| `S10-EDU-006` | How much of your week goes into scheduling batches and teachers? | Scheduling batches and teachers. |
| `S10-EDU-007` | Where does your batch and teacher schedule actually live? | Batch and teacher schedule. |
| `S10-EDU-008` | When did you last have a clash or double booking? | Class or room double bookings presume scheduled teaching. |
| `S10-EDU-009` | Can you see all batches and teacher availability in one place? | Batches and teacher availability. |
| `S10-EDU-302-1` | How much does the institute earn from classes you do not teach yourself? | Institute income from classes others teach. |
| `S10-EDU-302-2` | Which of your classes could a trained teacher take? | Classes a trained teacher could take. |
| `S10-EDU-303-1` | What share of families enrol for the institute rather than for you? | Families enrolling for the institute. |
| `S10-EDU-306-1` | Why did your last few teachers leave? | Teachers leaving presumes teaching staff. |
| `S10-EDU-306-2` | Is there a progression path for a junior teacher? | Junior teacher progression presumes teaching staff. |
| `S10-EDU-309-1` | Could a new teacher run your main course from what is written? | New teacher running the course presumes teaching staff. |

### Energy, CleanTech & Renewables

| Code | Question | Why |
|---|---|---|
| `S0-ENR-302-1` | How many site visits do you attend personally? | Personal attendance at installation site visits; presumes running installation work. |
| `S0-ENR-304-1` | Who is responsible for a system after it is installed? | Ownership of installed systems presumes founder runs installations. |
| `S0-ENR-304-2` | Do you check what installed systems are actually producing? | Checking output of systems the founder installed; installer operation. |
| `S0-ENR-305-1` | Can anyone working at the site approve a small change to the agreed work (a variation)? | On-site variation approval presumes running physical installation crews. |
| `S0-ENR-305-2` | Do you know what a day of site delay costs? | Cost of a site delay presumes physical installation projects. |
| `S0-ENR-306-1` | Is your installation method written down? | Written installation method presumes founder performs installations. |
| `S0-ENR-306-2` | When you last hired installers, how did you check their skill? | Hiring installers is the trade's own field staff role. |
| `S0-ENR-309-1` | Do you compare the output you promised in your quote with what the system actually produced? | Quoted vs actual system output presumes founder installs systems. |
| `S0-ENR-309-2` | Do you write down what made a site difficult? | Recording difficult sites presumes physical installation work. |
| `S01-ENR-001` | On your last project, was the final cost the same as what you quoted? | Final project cost vs quote presumes running installation projects. |
| `S01-ENR-002` | Do you do a site visit before giving a price? | Site visit before pricing presumes installation operation. |
| `S01-ENR-011` | If the equipment you installed last year stops working, who fixes it and who pays? | Repairing equipment the founder installed presumes installation operation. |
| `S01-ENR-012` | Do you earn anything after the installation is done? | Revenue after installation presumes founder performs installations. |
| `S01-ENR-015` | Do you have a list of every site, what was installed and when? | List of every installed site presumes installation operation. |
| `S01-ENR-019` | Is your second installation faster and cheaper than your first? | Speed of successive installations presumes founder does installations. |
| `S01-ENR-020` | When a site goes wrong, does anyone write down what happened? | Site going wrong presumes physical installation work. |
| `S01-ENR-302-1` | Is there a survey checklist someone else could follow? | Site survey checklist presumes physical site surveys. |
| `S01-ENR-302-2` | Do you have any day that is protected from site work? | Protected day from site work presumes founder does site work. |
| `S01-ENR-304-1` | Last time an installed system produced less than it should, who found out first? | Underperforming installed system presumes founder installs systems. |
| `S01-ENR-304-2` | Is there a list of sites with when each was last checked? | List of sites last checked presumes maintaining installed sites. |
| `S01-ENR-305-1` | How long does site work wait for your approval? | Site work waiting for approval presumes running site crews. |
| `S01-ENR-306-1` | Do you keep any installers between projects? | Retaining installers between projects is the trade's field staff. |
| `S01-ENR-306-2` | When you have to go back to fix a problem at a site, do you trace it to who installed that system? | Tracing faults to installer presumes running installation crews. |
| `S10-ENR-006` | How many sites are live now, and how many people service them? | Live sites and service staff presumes installation and maintenance operation. |
| `S10-ENR-007` | How long does a customer wait for a service visit? | Wait for a service visit presumes field service operation. |
| `S10-ENR-008` | If a site is in a city you have no team in, who attends it? | Attending sites in other cities presumes field service crews. |
| `S10-ENR-009` | Are scheduled maintenance visits actually happening on time? | Scheduled maintenance visits presume field service operation. |
| `S10-ENR-010` | Have complaints gone up as your number of sites has grown? | Complaints vs installed site count presumes installation operation. |
| `S10-ENR-012` | Do you know if each site is actually delivering what you promised? | Per-site delivered output presumes founder installed the sites. |
| `S10-ENR-013` | How do you find out a site is underperforming, from data or from the customer? | Detecting underperforming installed sites presumes installation operation. |
| `S10-ENR-302-1` | What share of installations are done without you being involved? | Share of installations without founder presumes running installations. |
| `S10-ENR-302-2` | Which site tasks could a trained person own fully? | Delegating site tasks presumes physical site work. |
| `S10-ENR-304-1` | How many of the sites you installed are producing less than they were designed to? | Underperforming sites the founder installed presumes installation operation. |
| `S10-ENR-304-2` | How do you check that the monthly checks on your installed sites actually happened? | Monthly checks on installed sites presumes maintenance operation. |
| `S10-ENR-306-1` | How often do customers call you back to fix an installation (callback rate), and is it improving? | Installation callback rate presumes founder performs installations. |
| `S10-ENR-306-2` | Why did your last few installers leave? | Installer attrition is the trade's own field staff. |

### Fashion & Apparel

| Code | Question | Why |
|---|---|---|
| `S0-FSH-001` | Who will actually stitch these clothes, and have you spoken to them? | Who stitches the clothes; garment production |
| `S0-FSH-002` | Do you know the smallest quantity a manufacturer will make for you? | Manufacturer minimum order quantity for garments |
| `S0-FSH-003` | Where would the fabric come from, and what does it cost? | Fabric sourcing and cost |
| `S0-FSH-004` | Do you know what one finished piece would cost you to make? | Cost to make one finished garment |
| `S0-FSH-005` | Has even one sample been stitched, or is it all still on paper? | Stitching a physical sample |
| `S0-FSH-006` | How many sizes will you make, and how did you decide? | Deciding garment sizes to manufacture |
| `S0-FSH-007` | Has anyone actually worn your design and told you how it fits? | Fit testing a worn garment design |
| `S0-FSH-009` | Do you have a size chart a buyer can measure against? | Size chart for garments the founder makes |
| `S0-FSH-010` | Are you assuming standard sizes will fit your customers? | Standard sizing assumptions for garments made |
| `S0-FSH-301-2` | What part of running a clothing brand have you never done before? | Presumes running a clothing brand |
| `S0-FSH-303-1` | Could someone else approve a sample without you? | Approving physical garment samples |
| `S0-FSH-304-1` | Who is responsible for getting samples finished on time? | Getting garment samples produced on time |
| `S0-FSH-307-1` | What does your clothing brand stand for, in terms of the kind of clothes you make? | Kind of clothes you make |
| `S0-FSH-307-2` | Does your next collection of clothes match what your brand stands for? | Next collection of clothes produced |
| `S01-FSH-003` | Have you measured a stitched garment against your own size chart? | Measuring stitched garments against size chart |
| `S01-FSH-007` | Do you order the same quantity in every size? | Production quantity per garment size |
| `S01-FSH-009` | Are you still reordering colours that never sold well? | Reordering garment colours for stock |
| `S01-FSH-010` | How much money is sitting in stock that is not selling? | Money sitting in unsold garment stock |
| `S01-FSH-011` | Does the same style come out the same in every batch? | Batch-to-batch garment production consistency |
| `S01-FSH-012` | Does your manufacturer get a written specification or a verbal brief? | Specification given to garment manufacturer |
| `S01-FSH-013` | Has a unit ever changed the fabric without telling you? | Manufacturing unit changing fabric |
| `S01-FSH-019` | How much of your stock ends up sold at a discount? | Share of physical stock sold at discount |
| `S01-FSH-301-1` | How did you decide how many of each size to make last time? | Deciding production quantity per size |
| `S01-FSH-301-2` | How much money is sitting in stock you have not sold? | Money in unsold stock |
| `S01-FSH-302-2` | Who talks to your tailor or factory day to day? | Dealing with tailor or factory daily |
| `S01-FSH-304-2` | What has to be finished before a new design moves from the design team to production and stock? | Design handover to production and stock |
| `S01-FSH-305-2` | How does a bestseller get reordered? | Reordering bestseller stock |
| `S01-FSH-307-2` | After last season, what decided which pieces you made next? | Which garment pieces you made next |
| `S10-FSH-004` | Do you forecast by style, or by each size and colour separately? | Stock forecasting by size and colour |
| `S10-FSH-005` | How much warehouse space is taken up by slow moving variants? | Warehouse space for slow variants |
| `S10-FSH-006` | How do your units compare on price, quality and delivery time? | Comparing garment manufacturing units |
| `S10-FSH-007` | How much do lead times vary between your manufacturers? | Manufacturer lead time variation |
| `S10-FSH-009` | How do you decide which unit gets which order? | Allocating orders to manufacturing units |
| `S10-FSH-010` | Can a customer tell which unit made their garment from the quality? | Garment quality by manufacturing unit |
| `S10-FSH-016` | How many months of stock are you holding right now? | Months of physical stock held |
| `S10-FSH-017` | How long before a sale does your money go out for that stock? | Cash outlay for stock before sale |
| `S10-FSH-018` | Is there any limit on how much inventory you will carry? | Inventory carrying limit |

### Food & Beverage / FoodTech

| Code | Question | Why |
|---|---|---|
| `S0-FNB-003` | Are you planning to cook at home and sell it? | Presumes founder cooks food themselves |
| `S0-FNB-005` | Where would the food actually be cooked or made, and is that place allowed to? | Where food is physically cooked; kitchen premises |
| `S0-FNB-008` | How many units could you make in a single day? | Daily food production capacity of founder's kitchen |
| `S0-FNB-014` | Has anyone made it in a big batch, or only small home portions? | Cooking in big batches; kitchen production |
| `S0-FNB-302-1` | How many services (meal shifts, such as lunch or dinner) a week do you personally work? | Meal shifts founder personally works in the restaurant |
| `S0-FNB-309-2` | If your head cook left, what would you lose? | Head cook is a trade kitchen staff role |
| `S01-FNB-001` | What percentage of what you make ends up thrown away? | Share of food made that is thrown away; kitchen production |
| `S01-FNB-002` | How do you decide how much to make each day? | Deciding daily food production quantity |
| `S01-FNB-007` | Does the food taste the same whoever is on shift? | Food taste consistency across kitchen shifts |
| `S01-FNB-009` | Does anyone taste or check an order before it is dispatched? | Tasting cooked orders before dispatch; kitchen work |
| `S01-FNB-301-1` | How much food do you throw away in a week? | Weekly food waste from own kitchen |
| `S01-FNB-305-2` | How often do you get called during a service? | Called during a service (meal shift); restaurant operation |
| `S10-FNB-011` | How many of the people who make your food have left in the last year? | Turnover of people who make the food |
| `S10-FNB-012` | How does a new cook learn your way of making things? | Training a new cook |
| `S10-FNB-013` | Does each station have a written procedure? | Kitchen station procedures |
| `S10-FNB-014` | If your head cook left tomorrow, what would break? | Head cook leaving; kitchen staff role |

### Healthcare & HealthTech / MedTech

| Code | Question | Why |
|---|---|---|
| `S01-HLT-012` | Are your clinicians full time, or fitting you around other work? | Employment of clinicians presumes running clinical service |
| `S10-HLT-008` | Do you check whether clinicians actually follow your protocols? | Clinicians following protocols presumes running clinical staff |

### Hospitality, Travel & Tourism

| Code | Question | Why |
|---|---|---|
| `S0-TRV-014` | Do you know what it costs you to host one guest for one night? | Cost of hosting one guest per night |
| `S0-TRV-015` | In the cost of hosting one guest for one night, have you counted cleaning, linen, utilities and staff? | Cleaning, linen, utilities of hosting guests |
| `S0-TRV-302-2` | Do you get time to plan and improve your place, rather than only doing the daily work in it? | Improving your place, the property |
| `S0-TRV-304-1` | Who is responsible for housekeeping standards? | Housekeeping standards for rooms |
| `S0-TRV-304-2` | Is there a written standard for a room being ready? | Room readiness standard |
| `S01-TRV-011` | Would a guest get the same experience whoever was on shift? | Guest hosting experience across staff shifts |
| `S01-TRV-014` | Does anyone check the room or arrangement before the guest arrives? | Checking room before guest arrival |
| `S01-TRV-018` | When someone cancels late, can you fill that room again? | Refilling a room after late cancellation |
| `S01-TRV-302-2` | Is there a maintenance schedule, or do things get fixed when they break? | Property maintenance schedule |
| `S01-TRV-303-1` | Do reviews mention you personally more than the place? | Reviews of founder-host versus the place |
| `S01-TRV-303-2` | What happens to the guest experience when you are away? | In-person guest experience when host away |
| `S01-TRV-304-1` | When a room was not ready, whose job was it? | Room not ready, housekeeping responsibility |
| `S10-TRV-006` | How many service staff have left in the last year? | Hospitality service staff attrition |
| `S10-TRV-018` | What occupancy (share of rooms or seats filled) do you now need just to cover your costs? | Room or seat occupancy break-even |
| `S10-TRV-020` | Is anything checked for guest safety on a fixed schedule? | Scheduled guest safety checks on premises |
| `S10-TRV-024` | How much money would adding your next room or vehicle need? | Adding a room or vehicle |
| `S10-TRV-025` | How long would a new room or vehicle take to pay for itself? | Payback on a room or vehicle |
| `S10-TRV-301-1` | What was your occupancy last quarter, and was it what you planned? | Room occupancy last quarter |
| `S10-TRV-302-2` | Could the place run a full week without you? | The place running without founder |
| `S10-TRV-303-2` | What about running your place is not written down anywhere? | Running your place, undocumented |

### Industrial & Manufacturing

| Code | Question | Why |
|---|---|---|
| `S0-MFG-001` | What would the machinery cost to buy and install? | Buying and installing factory machinery |
| `S0-MFG-002` | Have you counted the space, power connection and utilities? | Factory space, power connection and utilities |
| `S0-MFG-003` | How much money do you need just to buy raw material before selling? | Raw material purchase for own production |
| `S0-MFG-005` | Do you think you can start production on a small budget? | Starting own production |
| `S0-MFG-007` | Do you think you can set up a unit on any premises you find? | Premises for setting up a manufacturing unit |
| `S0-MFG-012` | In the cost of making one unit, have you included labour and power? | Labour and power cost of making units |
| `S0-MFG-013` | Have you allowed for wastage and rejected pieces? | Production wastage and rejected pieces |
| `S0-MFG-014` | Have you spread rent, salaries and machine cost across each unit? | Machine cost and rent spread across manufactured units |
| `S0-MFG-301-2` | What part of running a factory have you never done? | Running a factory |
| `S0-MFG-302-2` | Is there a maintenance schedule, or do things get fixed when they break? | Machine maintenance schedule |
| `S0-MFG-303-1` | Are your machine settings written down? | Machine settings |
| `S0-MFG-303-2` | Could an operator run a job without asking you? | Machine operator staff role |
| `S0-MFG-305-1` | Can an operator stop the line? | Operator stopping the production line |
| `S0-MFG-305-2` | Is there a written rule for when to accept a part that is outside the allowed limits (out of tolerance)? | Accepting out-of-tolerance manufactured parts |
| `S0-MFG-306-2` | How did you find your last operator? | Hiring machine operators |
| `S0-MFG-307-1` | Do you want high-quantity repeat production (volume work), or making to other companies' orders (job work)? | Volume vs job-work production mode of own factory |
| `S0-MFG-307-2` | Does the mix of jobs you take on now match the kind of work you want, volume work or job work? | Mix of production jobs taken on |
| `S0-MFG-309-1` | Do you write down what caused a bad batch? | Causes of bad production batches |
| `S0-MFG-309-2` | If your senior setter left, what would you lose? | Senior machine setter staff role |
| `S01-MFG-001` | What share of your machine capacity is actually being used? | Own machine capacity utilisation |
| `S01-MFG-002` | Did you buy the machine before you had the orders to fill it? | Buying machines |
| `S01-MFG-003` | Are your orders big enough to make a full production run worthwhile? | Production run sizing |
| `S01-MFG-004` | How much does low volume add to your cost per unit? | Low production volume raising unit cost |
| `S01-MFG-005` | Could you sell your spare capacity to someone else? | Selling spare factory capacity |
| `S01-MFG-006` | Out of 100 pieces you make, how many are rejected or reworked? | Rejected or reworked manufactured pieces |
| `S01-MFG-007` | Is rework treated as normal here? | Production rework |
| `S01-MFG-008` | When something is rejected, does anyone find out why? | Root cause of rejected manufactured pieces |
| `S01-MFG-009` | At what stage do you check quality, at the end or during? | In-process vs end production quality checks |
| `S01-MFG-010` | Is the cost of scrap included in the price of the good pieces? | Scrap cost of production |
| `S01-MFG-011` | How much have your material prices moved in the last year? | Raw material price movement |
| `S01-MFG-012` | Is there any material you can only get from one supplier? | Single-source raw material for production |
| `S01-MFG-013` | How many days of critical material do you keep in stock? | Critical raw material stock days |
| `S01-MFG-014` | How often do supplier deliveries arrive late? | Late material deliveries from suppliers |
| `S01-MFG-015` | Do you fix your selling price before you have secured the material? | Securing raw material before pricing |
| `S01-MFG-018` | How much of your money is sitting as material and finished stock? | Money tied in material and finished stock |
| `S01-MFG-301-2` | How much scrap and rework did you have last month? | Production scrap and rework |
| `S01-MFG-302-1` | Which machine stops most often, and why? | Machine stoppages |
| `S01-MFG-302-2` | Can the line run a full shift without you? | Production line running a shift |
| `S01-MFG-303-2` | Where would a new setter learn your tolerances? | Machine setter learning tolerances |
| `S01-MFG-304-1` | When a bad batch went out, whose job was it to catch it? | Bad production batch shipped |
| `S01-MFG-304-2` | What must be checked before a batch leaves? | Checks before a production batch leaves |
| `S01-MFG-305-1` | When a part or process is off from the standard, how long does it wait for a decision? | Off-standard part or production process |
| `S01-MFG-306-1` | Do candidates run a real part before you hire? | Candidates running a real part on machines |
| `S01-MFG-306-2` | Who trains a new operator? | Training machine operators |
| `S01-MFG-309-1` | Which machine or production fault have you now had to work out twice? | Machine or production faults |
| `S01-MFG-309-2` | Where would a setter look up a known fix? | Machine setter staff role |
| `S10-MFG-005` | Do you service machines on a schedule or only when they break? | Machine servicing |
| `S10-MFG-006` | How many production hours did you lose to breakdowns last month? | Production hours lost to breakdowns |
| `S10-MFG-007` | Do you keep spares for the parts that fail most often? | Machine spare parts |
| `S10-MFG-008` | Is there a written maintenance schedule for each machine? | Machine maintenance schedule |
| `S10-MFG-009` | Have you missed a customer delivery because a machine stopped? | Machine stoppage missing deliveries |
| `S10-MFG-010` | Is there a written safety procedure for each machine? | Machine safety procedures |
| `S10-MFG-011` | What safety training does a new worker get before touching a machine? | Worker safety training on machines |
| `S10-MFG-012` | Where do you record accidents and near misses? | Factory accidents and near misses |
| `S10-MFG-016` | If a customer audited your factory next week, would you pass? | Customer audit of your factory |
| `S10-MFG-017` | Can you trace a finished batch back to the material it came from? | Batch traceability to raw material |
| `S10-MFG-019` | Does your newest line match the quality of the original? | Quality across own production lines |
| `S10-MFG-020` | Is anything written down that someone could use to set up a new production line? | Setting up a new production line |
| `S10-MFG-021` | Do all your lines use the same suppliers and settings? | Suppliers and settings across production lines |
| `S10-MFG-022` | Can the first line run properly without you there? | Production line running without founder |
| `S10-MFG-023` | Does the same product cost the same to make on every line? | Manufacturing cost per production line |
| `S10-MFG-302-1` | How many minutes did you lose to stoppages last month? | Production stoppages |
| `S10-MFG-302-2` | How many of the hours you work could a trained operator do instead? | Machine operator staff role |
| `S10-MFG-303-1` | Could you run a second shift with the people you have? | Running a second factory shift |
| `S10-MFG-304-2` | Which job in your factory still has no one responsible for it? | Jobs in your factory |
| `S10-MFG-305-1` | Which decisions still need you to come down to the factory floor? | Factory floor decisions |
| `S10-MFG-305-2` | Has anyone stopped the production line because of a problem and been thanked for it? | Stopping the production line |
| `S10-MFG-306-2` | Do you start hiring before a machine is left standing with no one to run it? | Machines standing without operators |
| `S10-MFG-307-2` | Which part can you make well every single time? | Manufacturing parts consistently |
| `S10-MFG-309-1` | What did last year's worst batch teach you, and where is it written? | Worst production batch |

### Legal & LegalTech

| Code | Question | Why |
|---|---|---|
| `S0-LGL-014` | What does it cost you to complete one matter? | Cost to complete a legal matter presumes running a legal practice. |
| `S0-LGL-015` | Do you record how many hours a matter actually takes? | Hours per legal matter presumes delivering legal work. |
| `S0-LGL-302-1` | How much of your week goes on practising law, and how much on running the company? | Time spent practising law presumes founder delivers legal service personally. |
| `S01-LGL-001` | What share of your revenue depends on your own hours? | Revenue tied to own billable hours presumes delivering legal service. |
| `S01-LGL-002` | If you took two weeks off, what would you earn? | Earnings if absent presumes founder personally delivers legal work. |
| `S01-LGL-003` | Can anyone else in your team run a matter end to end? | Running a legal matter end to end presumes a legal practice. |
| `S01-LGL-011` | Do you have templates, or do you draft from scratch each time? | Drafting legal documents presumes delivering legal service personally. |
| `S01-LGL-012` | How much of your drafting time is spent redoing similar work? | Drafting time redoing work presumes practising law. |
| `S01-LGL-013` | Is there a standard way of running each type of matter? | Standard way of running legal matters presumes a law practice. |
| `S01-LGL-014` | When a matter closes, is anything saved for next time? | Saving work when a matter closes presumes handling legal matters. |
| `S01-LGL-019` | Where did your last ten matters come from? | Source of last ten legal matters presumes a law practice. |
| `S01-LGL-303-1` | What happens to your deals when you are in court all week? | Being in court all week presumes founder practises law. |
| `S10-LGL-019` | Has routine drafting and research got quicker in your firm? | Routine drafting and research in the firm presumes practising law. |

### Logistics & Supply Chain

| Code | Question | Why |
|---|---|---|
| `S0-LOG-006` | What does one delivery actually cost you, beyond fuel? | Per-delivery cost beyond fuel presumes running own vehicles |
| `S0-LOG-007` | In the cost of one delivery, have you counted the driver's time and the wear on the vehicle? | Driver time and vehicle wear; own fleet operation |
| `S0-LOG-008` | Have you counted the cost of the return trip when it is empty? | Empty return trips of own vehicles |
| `S0-LOG-014` | Did you buy vehicles before or after confirming how much customers would actually ship with you? | Buying vehicles; fleet assets |
| `S0-LOG-306-2` | How did you find your last driver? | Hiring drivers, the trade's own staff role |
| `S01-LOG-008` | Can you reach a driver reliably during a trip? | Reaching own drivers during trips |
| `S01-LOG-010` | Do you service vehicles on a schedule or after they break down? | Servicing own vehicles |
| `S01-LOG-011` | Do you know your cost per kilometre? | Cost per kilometre of running own fleet |
| `S01-LOG-014` | How quickly must you pay for fuel and drivers? | Paying for fuel and drivers; own fleet costs |
| `S01-LOG-017` | Are there routes that only work because one driver knows them? | Routes dependent on one driver's knowledge |
| `S01-LOG-018` | How many drivers have left in the last year? | Driver turnover; trade's own staff |
| `S01-LOG-019` | How does a new driver learn your routes and standards? | Training new drivers on routes |
| `S01-LOG-020` | Do customers trust your company, or trust a specific driver? | Customer trust in a specific driver presumes own drivers |
| `S01-LOG-301-1` | How often do your trucks come back empty? | Own trucks returning empty |
| `S01-LOG-302-2` | Who does dispatch when you are not available? | Doing vehicle dispatch; physical fleet operation |
| `S01-LOG-306-1` | Do new drivers do a trial run that you assess? | Trial runs for new drivers |
| `S10-LOG-005` | Do you service vehicles ahead of likely failure, or after it happens? | Preventive servicing of own vehicles |
| `S10-LOG-006` | Do you track accident history for patterns? | Accident history of own fleet |
| `S10-LOG-008` | What does an hour of vehicle downtime actually cost you? | Cost of vehicle downtime |
| `S10-LOG-009` | Is there a standard way your team picks and sorts goods? | Warehouse picking and sorting by own team |
| `S10-LOG-010` | Do your inventory counts match what is actually in the warehouse? | Physical inventory counts in own warehouse |
| `S10-LOG-014` | Are driver hours recorded reliably? | Recording driver hours |
| `S10-LOG-301-1` | What did waiting time at customer sites cost you last month? | Vehicle waiting time at customer sites |
| `S10-LOG-306-2` | Do you start hiring drivers before a vehicle is left standing with no driver? | Hiring drivers before vehicles stand idle |

### Non-Profit / Social Impact

| Code | Question | Why |
|---|---|---|
| `S01-NGO-302-2` | Could someone else run a programme session? | Running programme sessions is in-person service delivery. |

### Pharmaceuticals & Biotech

| Code | Question | Why |
|---|---|---|
| `S01-PHM-005` | Is your production consistent from one batch to the next? | Batch-to-batch production consistency presumes running manufacturing. |
| `S01-PHM-302-2` | Which experiments that you run yourself could someone else run instead? | Experiments the founder personally runs presumes hands-on lab work. |
| `S10-PHM-009` | As you have increased production, has quality become less consistent? | Production quality while scaling presumes running manufacturing. |
| `S10-PHM-302-1` | Could your lab keep running for a month if you were not there? | Whether your lab keeps running presumes operating physical lab premises. |

### Retail

| Code | Question | Why |
|---|---|---|
| `S0-RTL-003` | Do you stock what suppliers offer or what customers ask for? | Choosing stock to carry from suppliers |
| `S0-RTL-006` | What does one unit actually cost you by the time it reaches the shelf? | Landed cost of a unit on the shelf |
| `S0-RTL-007` | Have you allowed for stock lost through shrinkage (stock that goes missing), damage and theft? | Physical stock shrinkage, damage and theft |
| `S0-RTL-009` | Have you counted what it costs to hold unsold stock? | Cost of holding unsold physical stock |
| `S0-RTL-011` | How did you decide how much stock to order? | Deciding how much stock to order |
| `S0-RTL-012` | Do you have any sales history to base ordering on? | Sales history for stock ordering |
| `S0-RTL-013` | What is your plan for stock that does not sell? | Plan for unsold physical stock |
| `S0-RTL-014` | Did you place a small test order before placing your full order? | Test stock order before full order |
| `S0-RTL-015` | Before committing to this location or way of selling, did you check how many people actually pass by or visit? | Footfall at a physical shop location |
| `S0-RTL-301-1` | Do you know how much money is tied up in stock that is selling slowly? | Money tied up in slow stock |
| `S0-RTL-301-2` | What part of running a shop have you never done? | Presumes running a shop |
| `S0-RTL-302-1` | How many days a week are you behind the counter? | Working behind the shop counter |
| `S0-RTL-302-2` | Do you get time to plan and improve the shop, rather than only doing the daily work in it? | Improving the shop premises and operation |
| `S0-RTL-303-1` | Are your rules for when and how much stock to reorder written down? | Stock reorder rules |
| `S0-RTL-303-2` | Could someone else place a stock order with your suppliers? | Placing stock orders with suppliers |
| `S0-RTL-304-1` | Who is responsible for restocking the shelves? | Restocking physical shelves |
| `S0-RTL-304-2` | Is there a written standard for how the shop should look when it is ready for customers? | Shop floor presentation standard |
| `S0-RTL-305-2` | Is there a written rule for discounting damaged stock? | Discounting damaged physical stock |
| `S0-RTL-307-2` | Could the way you run this shop be copied? | How you run this shop |
| `S01-RTL-001` | How often do your bestsellers run out? | Bestseller stock running out |
| `S01-RTL-002` | How much of your shelf space and cash is tied up in products that sell slowly? | Shelf space and cash in slow stock |
| `S01-RTL-003` | Do you reorder on a schedule or only when you notice something is gone? | Stock reordering routine |
| `S01-RTL-005` | Can you see your current stock levels, as they change, across every place you sell? | Live stock levels across selling places |
| `S01-RTL-006` | Does the same item cost the same online and in store? | Pricing online versus in physical store |
| `S01-RTL-009` | How many frontline staff have left in the last year? | Frontline shop staff attrition |
| `S01-RTL-302-2` | Can the shop open and close without you? | Opening and closing the shop |
| `S01-RTL-303-1` | What happens to ordering when you are away a week? | Stock ordering while founder is away |
| `S01-RTL-305-2` | How does a bestseller get reordered? | Reordering bestseller stock |
| `S10-RTL-010` | Is your inventory growing faster than your sales? | Inventory growth versus sales |
| `S10-RTL-011` | Do you track how quickly your stock actually sells and gets replaced? | Stock turnover and replenishment |
| `S10-RTL-013` | Do you have a loan or credit line big enough to cover the real gap between paying for stock and getting paid by customers? | Financing gap for buying stock |
| `S10-RTL-014` | Has your shrinkage (stock lost to theft, damage or errors) gone up as you have grown? | Stock shrinkage growth |
| `S10-RTL-305-2` | Has a best-selling item ever run out of stock because it was waiting for your decision? | Bestseller stockout awaiting founder decision |
| `S10-RTL-308-2` | What did being out of stock cost you last month? | Cost of physical stockouts |

### Sports, Fitness & Wellness

| Code | Question | Why |
|---|---|---|
| `S0-SPF-006` | What does one class or session actually cost you, beyond trainer pay? | Per-session cost including trainer pay presumes running in-person classes |
| `S0-SPF-007` | Have you included the cost of space and equipment in the cost of each session? | Space and equipment cost per session presumes physical gym |
| `S0-SPF-008` | Do you count no shows and cancellations as lost revenue? | No-shows to classes presume scheduled in-person sessions |
| `S0-SPF-010` | Do you know how many people must attend a class for it to cover its costs (break even)? | Per-class attendance break-even presumes running physical classes |
| `S0-SPF-012` | Did you plan how many members and classes you can handle (your capacity) around a specific income target? | Capacity of classes presumes in-person class operation |
| `S0-SPF-014` | Did you run a test period before committing to the full facility? | Test period before committing to a facility |
| `S0-SPF-015` | Did you check real foot traffic or demand before choosing this location? | Foot traffic and location choice for premises |
| `S0-SPF-301-2` | What part of running a gym have you never done? | Asks about running a gym |
| `S0-SPF-302-1` | How many classes a week do you teach yourself? | Founder teaching classes in person |
| `S0-SPF-303-2` | Could another coach run your session the same way? | Another coach running your session presumes coaching staff |
| `S0-SPF-305-1` | Can a coach pause a membership without you? | Coach pausing memberships presumes gym coaching staff |
| `S0-SPF-306-1` | Do you write the job down before hiring a coach? | Hiring a coach is a trade staff role |
| `S0-SPF-306-2` | Where did your last coach come from? | Sourcing coaches is a trade staff role |
| `S0-SPF-307-1` | What is this gym trying to be? | Asks what your gym is trying to be |
| `S0-SPF-307-2` | Does the way you sell memberships match what your gym is trying to be? | Asks about your gym's membership sales identity |
| `S0-SPF-308-1` | What matters most for the gym this quarter? | Priorities for the gym this quarter |
| `S0-SPF-308-2` | How many gym projects are in progress? | Gym projects in progress |
| `S0-SPF-309-2` | If your head coach left, what would you lose? | Head coach leaving presumes gym coaching staff |
| `S01-SPF-005` | How many trainers or instructors have left in the last year? | Trainer and instructor turnover is gym staff role |
| `S01-SPF-006` | Have members left shortly after a favourite trainer left? | Members following trainers presumes in-person training staff |
| `S01-SPF-007` | How does a new instructor learn your standards and style? | Onboarding instructors presumes gym teaching staff |
| `S01-SPF-008` | Does class quality vary noticeably depending on who teaches it? | Class quality by teacher presumes in-person classes |
| `S01-SPF-009` | Is equipment serviced on a schedule or only after it breaks? | Servicing gym equipment is a physical asset |
| `S01-SPF-010` | Is there a maintenance calendar for equipment and facility? | Equipment and facility maintenance calendar |
| `S01-SPF-011` | Do members find facility problems before staff do? | Facility problems presume physical premises |
| `S01-SPF-012` | Is there a budget set aside for replacing equipment? | Equipment replacement budget presumes physical gym assets |
| `S01-SPF-017` | Do you consistently collect and update waivers (signed forms where members accept the risks)? | Physical-risk waivers presume in-person training at facility |
| `S01-SPF-019` | Is there a standard process for responding to an injury? | Injury response process presumes in-person training floor |
| `S01-SPF-020` | Are your staff trained on emergency response? | Staff emergency response training presumes physical facility |
| `S01-SPF-302-1` | Could another coach take one of your classes? | Another coach taking your classes presumes in-person teaching |
| `S01-SPF-303-1` | Does attendance drop when you are away? | Attendance dropping when founder away presumes founder teaches |
| `S01-SPF-303-2` | Do members mention you personally more than the gym? | Founder versus the gym presumes running a gym |
| `S01-SPF-305-1` | What is the biggest offer a coach can make to a member without asking you first? | Coaches making offers to members are gym sales staff |
| `S01-SPF-306-1` | When you hire a coach, do candidates run a real session that you judge? | Coach hiring via real session presumes in-person coaching |
| `S01-SPF-306-2` | Does class quality vary by coach? | Class quality by coach presumes in-person classes |
| `S01-SPF-308-2` | What did the gym choose to stop or put on hold this month? | What the gym chose to stop |
| `S01-SPF-309-2` | Which class times never fill? | Unfilled class times presume scheduled in-person classes |
| `S10-SPF-007` | Can your original location run without a specific person present? | Original location running presumes physical gym premises |
| `S10-SPF-010` | Can you list every trainer certification and its expiry date? | Trainer certifications presume gym training staff |
| `S10-SPF-013` | Have the same safety incidents come up more than once? | Repeated safety incidents presume physical facility |
| `S10-SPF-014` | Can members book and check in digitally, or is it still manual? | Member check-in presumes physical facility |
| `S10-SPF-015` | Do you have any data on how members actually use the facility? | Facility usage data presumes physical premises |
| `S10-SPF-020` | As you add more trainers, is the way you pay them causing disputes? | Trainer pay disputes presume gym trainer staff |
| `S10-SPF-021` | Are your top trainers paid in line with the revenue they generate? | Top trainer pay presumes gym trainer staff |
| `S10-SPF-022` | Is there a clear path for a trainer to earn more or advance? | Trainer career path presumes gym trainer staff |
| `S10-SPF-302-1` | Could your class timetable run for a week without you? | Class timetable presumes in-person classes run by founder |
| `S10-SPF-302-2` | How many of the hours you work could be done by a trained coach? | Work done by a trained coach presumes coaching role |
| `S10-SPF-305-2` | How do you check the decisions your coaches make, without making those decisions yourself? | Checking coaches' decisions presumes gym coaching staff |
| `S10-SPF-306-1` | What training or support does a new coach get in their first month? | New coach training presumes gym coaching staff |
| `S10-SPF-306-2` | Do you start hiring before your class timetable becomes hard to staff? | Staffing class timetable presumes in-person classes |
| `S10-SPF-308-1` | Which gym project has been unfinished longest? | Unfinished gym project |
| `S10-SPF-309-1` | What did last year at the gym teach you, and where is it written? | Lessons from last year at the gym |
| `S10-SPF-309-2` | How does a new coach learn what your gym has already tried? | New coach learning gym history presumes gym staff |

### Telecommunications

| Code | Question | Why |
|---|---|---|
| `S0-TEL-014` | Is your timeline for launching and expanding your network based on the best case, or a realistic case? | Physical network launch and expansion timeline presumes building a network. |
| `S0-TEL-015` | Have you researched the permits you actually need, including right of way approvals (permission to lay cables or put up equipment on land you do not own)? | Right-of-way permits for cables and equipment presume physical network build. |
| `S0-TEL-301-1` | Do you know how many subscribers one site needs to cover its costs (break even)? | Subscribers per site break-even presumes owning network sites. |
| `S01-TEL-301-2` | How long will it take for your last network build to pay back its cost? | Payback of a physical network build presumes owning network infrastructure. |
| `S01-TEL-305-2` | Who can send an engineer out to a job? | Dispatching field engineers to jobs is the operator's field staff. |
| `S10-TEL-301-1` | Which of your sites do not yet earn enough to cover their costs, and what will you do about them? | Per-site cost coverage presumes owning physical network sites. |
| `S10-TEL-306-2` | Do you start hiring before your network build-out needs the people? | Hiring for network build-out presumes building physical network. |

### Textiles

| Code | Question | Why |
|---|---|---|
| `S0-TXT-007` | In the cost of one finished unit, have you included labour and finishing costs? | Labour and finishing cost of own production |
| `S0-TXT-008` | Have you counted wastage and rejects as a real cost? | Production wastage and rejects |
| `S0-TXT-011` | How did you decide how much to produce? | Deciding own production quantity |
| `S0-TXT-012` | Did you run a sample or test batch before a full production run? | Sample batch before full production run |
| `S0-TXT-013` | Did you have a confirmed order before you bought or ordered raw material? | Buying raw material for production |
| `S0-TXT-014` | What is your plan for stock that does not sell? | Unsold physical stock from own production |
| `S0-TXT-301-1` | Do you know what it actually costs you to make one metre of fabric? | Cost per metre of fabric produced |
| `S0-TXT-301-2` | What part of running a mill have you never done? | Running a mill |
| `S0-TXT-302-1` | What fills most of your day at the mill? | Day at the mill |
| `S0-TXT-302-2` | Do you get time to plan and improve the mill, rather than only handling the daily work in it? | Planning and running the mill |
| `S0-TXT-303-1` | Are your dye recipes written down? | Dye recipes of own production |
| `S0-TXT-303-2` | Could a supervisor set a loom without asking you? | Supervisor setting looms |
| `S0-TXT-304-1` | Who checks the quality of a lot (batch of fabric)? | Quality checking fabric lots produced |
| `S0-TXT-304-2` | Is there a written standard for deciding whether a lot (batch of fabric) passes? | Pass standard for produced fabric lots |
| `S0-TXT-305-1` | Can a supervisor stop a lot (batch of fabric) from going ahead? | Supervisor stopping a production lot |
| `S0-TXT-305-2` | Is there a written tolerance rule (how far a lot can be from the standard and still pass)? | Tolerance rule for produced fabric lots |
| `S0-TXT-307-1` | Do you want to grow your own brand, or do job work (making to other companies' orders)? | Own brand vs job work production mode |
| `S0-TXT-307-2` | Does your current mix of orders match what you want: your own brand or job work? | Production order mix of the mill |
| `S0-TXT-308-2` | How many big projects at the mill are running at the same time? | Projects at the mill |
| `S0-TXT-309-1` | Do you write down what caused a bad lot? | Causes of bad fabric lots |
| `S0-TXT-309-2` | If your senior supervisor left, what would you lose? | Senior mill supervisor staff role |
| `S01-TXT-001` | Do you track how often buyers reject your goods? | Buyer rejection of produced physical goods |
| `S01-TXT-002` | Do quality issues get caught internally, or only at buyer inspection? | Production quality caught before buyer inspection |
| `S01-TXT-003` | Is there a standard quality check before goods ship? | Quality check before goods ship |
| `S01-TXT-004` | Have the same defects shown up across more than one batch? | Defects across production batches |
| `S01-TXT-005` | Have raw material prices moved after you already priced an order? | Raw material price movement on orders |
| `S01-TXT-006` | Do you have any plan to handle rises and falls in the prices of your raw materials and other inputs? | Hedging raw material input prices |
| `S01-TXT-007` | Do your contracts allow adjusting price when raw material costs change? | Raw material price clauses in production contracts |
| `S01-TXT-009` | Are there production steps that only work because of one specific worker? | Production steps dependent on one worker |
| `S01-TXT-012` | What happens to production when a key worker is unavailable? | Production when key worker is absent |
| `S01-TXT-014` | How quickly must you pay for raw material and labour? | Paying for raw material and production labour |
| `S01-TXT-301-1` | How much did you reject last month, and what did it cost? | Production rejects and their cost |
| `S01-TXT-302-2` | Can the mill run a shift without you? | Mill running a shift |
| `S01-TXT-303-2` | Where would a new setter learn your settings? | Machine setter learning settings |
| `S01-TXT-304-1` | When a bad lot shipped, whose job was it to catch it? | Bad fabric lot shipped |
| `S01-TXT-304-2` | What must be checked before dispatch? | Checks before physical goods dispatch |
| `S01-TXT-305-1` | When there is a question about whether a colour shade is right, how long does it wait for a decision? | Colour shade decisions in dyeing |
| `S01-TXT-306-1` | Before you hire someone, do they run a real production lot? | Candidates running a production lot |
| `S01-TXT-307-1` | Last quarter, what share of your work was job work (processing other people's material for a fee)? | Job work processing others' material |
| `S01-TXT-308-2` | What did the mill delay this month? | Delays at the mill |
| `S01-TXT-309-2` | Where would a setter look up a known fix? | Machine setter staff role |
| `S10-TXT-004` | Is your production being shaped by one buyer rather than your wider business? | Own production shaped by one buyer |
| `S10-TXT-005` | As you have increased production, has quality become less consistent? | Quality consistency as production grows |
| `S10-TXT-006` | Does a second production line match the first in output? | Second production line output |
| `S10-TXT-008` | If one production line failed, could you still fulfil orders? | Production line failure |
| `S10-TXT-013` | Is there any raw material you can only get from one supplier? | Single-source raw material |
| `S10-TXT-014` | Do you have a backup supplier for your key materials? | Backup supplier for raw materials |
| `S10-TXT-016` | Do you know how long your suppliers actually take to deliver? | Raw material supplier lead times |
| `S10-TXT-019` | Can you run a smaller, quicker batch for a fast moving trend? | Running small production batches |
| `S10-TXT-025` | Has your money or unsold stock been stuck in styles that went out of fashion? | Unsold physical stock in old styles |
| `S10-TXT-301-1` | Which product earns you the most per metre? | Earnings per metre of fabric produced |
| `S10-TXT-302-1` | What did rejects cost you last quarter? | Production reject cost |
| `S10-TXT-304-2` | Which job in your mill still has no one clearly responsible for it? | Jobs in your mill |
| `S10-TXT-305-1` | Which decisions still need you to come to the factory floor yourself? | Factory floor decisions |
| `S10-TXT-305-2` | Has anyone ever stopped a production batch because of a problem and been thanked for it? | Stopping a production batch |
| `S10-TXT-306-1` | Does quality vary by who is on shift? | Quality by production shift |
| `S10-TXT-306-2` | Do you start hiring workers before a loom stands idle for lack of people? | Looms idle for lack of workers |
| `S10-TXT-308-1` | Which project in your mill has been left unfinished the longest? | Projects in your mill |
| `S10-TXT-309-1` | What did last year's worst lots teach you, and where is it written? | Worst fabric lots produced |

### Transportation & Delivery

| Code | Question | Why |
|---|---|---|
| `S0-DLV-005` | Do you take any delivery job that comes in, or only ones that fit your focus? | Presumes founder takes and performs delivery jobs |
| `S0-DLV-006` | What does one delivery actually cost you, beyond fuel? | Per-delivery operating cost of running own deliveries |
| `S0-DLV-007` | Have you counted driver time and vehicle wear as cost? | Driver time and vehicle wear are fleet operator costs |
| `S0-DLV-008` | Do you count failed or returned deliveries as a cost? | Cost of failed deliveries borne by the delivery operator |
| `S0-DLV-011` | Did you check how many deliveries you would get before deciding how many vehicles to have? | Sizing own vehicle count |
| `S0-DLV-013` | Are you assuming drivers will simply be available when needed? | Availability of own drivers |
| `S0-DLV-014` | Did you run a test period before committing to a full fleet? | Test period before committing to own fleet |
| `S0-DLV-301-1` | Do you know what one delivery costs you? | Per-delivery operating cost of running own deliveries |
| `S0-DLV-301-2` | What part of running deliveries have you never done? | Running deliveries operation, like running your institute |
| `S0-DLV-302-2` | Do you get time to plan and improve the business, rather than only doing the daily delivery work? | Presumes founder does daily delivery work |
| `S0-DLV-303-1` | Is your route knowledge written down? | Own route knowledge for delivery operation |
| `S0-DLV-303-2` | Could someone else plan tomorrow's routes? | Planning tomorrow's delivery routes |
| `S0-DLV-305-1` | Can your dispatch team (who assign the deliveries) cancel a customer's fee without asking you? | Own dispatch team staff role |
| `S0-DLV-306-1` | Before hiring a rider, do you write down what the job involves? | Hiring riders, trade's own staff role |
| `S0-DLV-306-2` | How did you find your last rider? | Finding riders, trade's own staff role |
| `S0-DLV-309-2` | If your dispatcher left, what would you lose? | Own dispatcher staff role |
| `S01-DLV-005` | How many drivers have left in the last year? | Own driver attrition |
| `S01-DLV-007` | Do customers trust your company, or trust a specific driver? | Presumes own drivers serve customers |
| `S01-DLV-008` | How does a new driver learn your routes and standards? | Onboarding own drivers to routes |
| `S01-DLV-009` | Are vehicles serviced on a schedule or only after they break down? | Servicing own vehicles |
| `S01-DLV-011` | How often do breakdowns happen mid route? | Own vehicle breakdowns mid route |
| `S01-DLV-012` | Is there a budget set aside for vehicle replacement? | Budget for replacing own vehicles |
| `S01-DLV-014` | Have you ever compared cost between your routes or vehicles? | Cost comparison of own routes and vehicles |
| `S01-DLV-015` | Do you check for fuel theft or waste? | Fuel theft in own fleet |
| `S01-DLV-016` | Do you know your cost per delivery? | Per-delivery operating cost of running own deliveries |
| `S01-DLV-017` | What share of your orders now come through a platform or aggregator (another company's app that sends you orders)? | Fulfilling orders sent by aggregator platforms |
| `S01-DLV-018` | How much of your profit on each order goes to platform fees? | Aggregator fees on orders the operator fulfils |
| `S01-DLV-301-2` | Which route makes you the least money? | Profitability of own delivery routes |
| `S01-DLV-302-2` | Who does dispatch when you are not available? | Doing dispatch for own fleet |
| `S01-DLV-304-1` | Last time a parcel went missing, who was responsible for it? | Physical custody of missing parcels |
| `S01-DLV-305-2` | What is the biggest charge or amount your dispatch team can waive (let go) without asking you? | Own dispatch team staff role |
| `S01-DLV-306-1` | Do new riders do a trial day you assess? | Trial day for new riders |
| `S01-DLV-306-2` | Why did your last few riders leave? | Own rider attrition |
| `S01-DLV-308-1` | Have you worked out how much failed deliveries cost you? | Cost of failed deliveries borne by operator |
| `S01-DLV-309-1` | Which area or rider has failed you repeatedly? | Own riders failing |
| `S10-DLV-004` | Are your delivery routes shaped by one customer rather than your customers as a whole? | Own delivery routes |
| `S10-DLV-007` | Is your planning of riders, vehicles and space keeping up with your growth? | Planning own riders, vehicles and space |
| `S10-DLV-008` | Do newly added routes or hubs have the same backup options as the rest of your network? | Backup for own routes and hubs |
| `S10-DLV-009` | Can you list every driver and vehicle authorisation and its expiry date? | Driver and vehicle authorisations |
| `S10-DLV-014` | Is there a consistent process for handling accident claims? | Accident claims from own fleet |
| `S10-DLV-016` | Do you track patterns in accidents or damage claims? | Accident and damage patterns of own fleet |
| `S10-DLV-017` | Is anyone specifically responsible for managing your legal responsibility for accidents and damage? | Liability for own fleet accidents and damage |
| `S10-DLV-019` | Is dispatch and routing still handled manually? | Own dispatch and routing done manually |
| `S10-DLV-301-1` | What did failed delivery attempts cost you last month? | Cost of own failed delivery attempts |
| `S10-DLV-303-2` | What do you know about your routes that is not written down anywhere? | Own route knowledge |
| `S10-DLV-304-2` | Which rider has the most failed deliveries, and who is dealing with it? | Own riders with failed deliveries |
| `S10-DLV-305-1` | Which dispatch decisions still wait for you? | Own dispatch decisions |
| `S10-DLV-306-2` | Do you start hiring riders before a route is left with no rider? | Hiring riders for routes |
| `S10-DLV-307-1` | What delivery job have you refused, and why? | Refusing delivery jobs the operator would perform |
| `S10-DLV-309-2` | Do you check rider history before assigning a route? | Assigning riders to routes |

## Second site (`requires_multiple_locations`)

### Food & Beverage / FoodTech

| Code | Question | Why |
|---|---|---|
| `S01-FNB-307-1` | What would have to exist before you opened a second place? | Opening a second food outlet |
| `S10-FNB-001` | Does your newest location match the quality of your first one? | Newest location versus first location |
| `S10-FNB-002` | Is there anything written down that a new site could run from? | Documentation for running a new site |
| `S10-FNB-003` | Can your original site run properly without you there? | Original site running without founder; presumes several sites |
| `S10-FNB-005` | Was the first site fully systemised before you opened the second? | Systemising first site before opening second |
| `S10-FNB-301-1` | Does one outlet make more profit than another? Why? | Profit comparison between outlets |
| `S10-FNB-303-1` | Could you open a second place with the team you have? | Opening a second place |
| `S10-FNB-307-1` | What did you decide not to do because it could not be repeated the same way in other outlets? | Repeatability across other outlets |
| `S10-FNB-309-2` | How does a new outlet learn what the first one knows? | New outlet learning from the first |

### Hospitality, Travel & Tourism

| Code | Question | Why |
|---|---|---|
| `S0-TRV-307-1` | How many properties do you want in three years? | Number of properties in three years |
| `S0-TRV-307-2` | Could the way you run this place be copied to run another property? | Copying operation to another property |
| `S01-TRV-307-1` | What would have to exist before you opened a second property? | Opening a second property |
| `S10-TRV-001` | Does your newest property match the rating of your first one? | Newest property rating versus first |
| `S10-TRV-002` | Is there anything written down that a new site could run from? | Playbook for a new site |
| `S10-TRV-003` | Can your original property run properly without you there? | Original property running without founder, multi-site context |
| `S10-TRV-005` | Before you opened your second site, did your first one already run fully on clear systems and routines? | Readiness before opening second site |
| `S10-TRV-303-1` | Could you open a second property with the team you have? | Opening a second property |
| `S10-TRV-307-1` | What have you turned down because it would only work at this one place? | Ideas only working at this one place |
| `S10-TRV-307-2` | Which of your properties is the example the others should follow, and why? | Model property for others |

### Logistics & Supply Chain

| Code | Question | Why |
|---|---|---|
| `S10-LOG-303-1` | Could you run a second branch with the people you have? | Running a second branch |

### Non-Profit / Social Impact

| Code | Question | Why |
|---|---|---|
| `S0-NGO-309-1` | Do you write down what worked in each location? | What worked in each location presumes multiple sites. |
| `S01-NGO-309-1` | Which mistake have you now repeated in a second location? | Repeating mistakes in a second location. |
| `S10-NGO-014` | Do all your programme sites measure impact the same way? | Multiple programme sites measuring impact. |
| `S10-NGO-309-2` | How does a new location learn from the first one? | New location learning from the first one. |

### Pharmaceuticals & Biotech

| Code | Question | Why |
|---|---|---|
| `S10-PHM-010` | Does a second manufacturing site match the first in output? | Second manufacturing site matching the first. |
| `S10-PHM-012` | If one manufacturing site failed, could you still supply? | Supply continuity if one of several manufacturing sites fails. |

### Retail

| Code | Question | Why |
|---|---|---|
| `S01-RTL-307-1` | What would need to be in place before you could open a second shop? | Opening a second shop |
| `S10-RTL-005` | Does your newest location match the performance of the first? | Newest location versus first |
| `S10-RTL-006` | Is there anything written down that a new site could run from? | Playbook for a new site |
| `S10-RTL-007` | Can your original location run without you there? | Original location running without founder, multi-site context |
| `S10-RTL-008` | Do all your locations use the same suppliers and standards? | Suppliers and standards across locations |
| `S10-RTL-009` | Before you opened your second location, did your first one already run fully on clear systems and routines? | Readiness before opening second location |
| `S10-RTL-015` | Is preventing stock loss and theft handled the same way at every location? | Stock loss prevention across locations |
| `S10-RTL-017` | Is someone at each location responsible for the shrinkage number (stock lost to theft, damage or errors)? | Shrinkage owner at each location |
| `S10-RTL-303-1` | Could you open a second shop with the people you have? | Opening a second shop |
| `S10-RTL-307-1` | What did you decide not to do because it could not be repeated the same way in other shops? | Repeatability across other shops |
| `S10-RTL-307-2` | Which of your shops is the example the others should follow, and why? | Model shop for other shops |

### Sports, Fitness & Wellness

| Code | Question | Why |
|---|---|---|
| `S10-SPF-005` | Does your newest location match the performance of the first? | Compares newest location with the first |
| `S10-SPF-006` | Is there anything written down that a new site could run from? | Playbook for opening a new site |
| `S10-SPF-008` | Do all your locations use the same standards and equipment? | Standards and equipment across multiple locations |
| `S10-SPF-009` | Before you opened your second site, did your first one already run fully on clear systems and routines? | Readiness before opening a second site |
| `S10-SPF-025` | Would a member notice a difference in quality between your locations? | Quality differences between locations |
| `S10-SPF-303-1` | Could you open a second location with the coaches you have now? | Opening a second location with current coaches |

### Textiles

| Code | Question | Why |
|---|---|---|
| `S10-TXT-303-1` | Could you run a second unit with the people you have? | Running a second production unit |

### Transportation & Delivery

| Code | Question | Why |
|---|---|---|
| `S10-DLV-303-1` | Could you run a second city with the people you have? | Running operations in a second city |
