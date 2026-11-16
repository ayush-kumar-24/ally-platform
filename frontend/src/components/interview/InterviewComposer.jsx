/**
 * components/interview/InterviewComposer.jsx — the answer box, shared by all
 * three phases.
 *
 * Each phase used to carry its own copy of this markup, and they had drifted:
 * Current Problem's mic button lacked the `mic` class (so it rendered as a
 * plain grey button, unlike the other two) and never showed VoiceBars while
 * recording, so the founder had no sign the mic was live. One component, one
 * behaviour.
 *
 * Reuses the existing .ci-row/.ci-btn styling -- VoiceBars' own CSS hangs off
 * `.ci-row.voice-live` -- and only adds the focus-mode frame around it.
 */

import VoiceBars from '../VoiceBars';

const MicIcon = () => (
  <svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0014 0M12 18v3" /></svg>
);
const SendIcon = () => (
  <svg viewBox="0 0 24 24"><line x1="22" y1="2" x2="11" y2="13" /><polygon points="22 2 15 22 11 13 2 9 22 2" /></svg>
);

/**
 * @param {object} props
 * @param {string} props.id            textarea id (tests and the label use it)
 * @param {import('react').Ref} props.taRef
 * @param {string} props.value
 * @param {(v: string) => void} props.onChange
 * @param {(v: string) => void} props.onSend
 * @param {boolean} props.disabled     no typing at all (busy, done, failed)
 * @param {string} props.placeholder
 * @param {object} props.voice         useVoiceInput() result
 * @param {import('react').ReactNode} props.hint
 */
export default function InterviewComposer({
  id, taRef, value, onChange, onSend, disabled, placeholder, voice, hint,
}) {
  const live = voice.status !== 'idle';
  return (
    <div className="iv-composer">
      <div className="iv-composer-in">
        <div className={`ci-row${live ? ' voice-live' : ''}`}>
          {live && (
            <VoiceBars
              getLevel={voice.getLevel}
              label={voice.status === 'transcribing' ? 'Transcribing…' : 'Listening…'}
              hint={voice.status === 'recording' ? 'Enter to stop · Esc to discard' : null}
            />
          )}
          <label className="sr-only" htmlFor={id}>Your answer to Ally</label>
          <textarea
            id={id}
            ref={taRef}
            rows={1}
            placeholder={placeholder}
            value={value}
            onChange={e => onChange(e.target.value)}
            disabled={disabled}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); onSend(value); }
            }}
          />
          <button
            className={`ci-btn mic${voice.status === 'recording' ? ' recording' : ''}`}
            type="button"
            title="Answer by voice"
            aria-label="Answer by voice"
            aria-pressed={voice.status === 'recording'}
            disabled={disabled || voice.status === 'transcribing'}
            onClick={voice.toggle}
          >
            <MicIcon />
          </button>
          <button
            className="ci-btn send"
            type="button"
            title="Send"
            aria-label="Send answer"
            disabled={disabled || !value.trim()}
            onClick={() => onSend(value)}
          >
            <SendIcon />
          </button>
        </div>
        <div className="iv-composer-hint">
          <span>{hint}</span>
          <span className="iv-kbd" aria-hidden="true"><kbd>Enter</kbd> to send · <kbd>Shift</kbd>+<kbd>Enter</kbd> new line</span>
        </div>
      </div>
    </div>
  );
}
