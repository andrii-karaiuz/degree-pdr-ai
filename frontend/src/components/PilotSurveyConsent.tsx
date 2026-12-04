import {useId} from 'react';

export function PilotSurveyConsent({checked, disabled, note, onChange, onOpenDocument}: {
  checked: boolean;
  disabled: boolean;
  note?: string;
  onChange: (checked: boolean) => void;
  onOpenDocument: () => void;
}) {
  const title = useId();
  const description = useId();
  return <section className="pilot-survey-consents" aria-labelledby={title}>
    <h2 id={title}>Участь у дослідженні</h2>
    <label className="pilot-consent-choice">
      <input type="checkbox" checked={checked} disabled={disabled} required
        aria-describedby={note ? description : undefined} onChange={event => onChange(event.target.checked)}/>
      <span>Я ознайомився(-лася) з умовами дослідження та добровільно погоджуюся на участь, обробку навчальних результатів і збір поведінкових даних для дослідження адаптивного навчання.</span>
    </label>
    <div className="pilot-consent-detail">
      <button type="button" className="text-button" onClick={onOpenDocument}>Умови дослідження та обробки даних</button>
      {note && <p id={description}>{note}</p>}
    </div>
  </section>;
}
