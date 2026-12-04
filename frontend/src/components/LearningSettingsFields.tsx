import type { Preferences } from '../preferences';
import { SettingsSelect } from './SettingsSelect';

export function LearningSettingsFields({ value, disabled, onChange }: {
  value: Preferences;
  disabled: boolean;
  onChange: (patch: Partial<Preferences>) => void;
}) {
  return <>
    <section className="cabinet-setting-group">
      <h2>Тестування</h2>
      <fieldset disabled={disabled} className="settings-fields">
        <SettingsSelect label="Стандартна кількість запитань" value={value.question_count}
          onChange={event=>onChange({question_count:event.target.value as Preferences['question_count']})}>
          <option value="10">10</option><option value="20">20</option><option value="all">Усі доступні</option>
        </SettingsSelect>
        <label className="settings-toggle"><span>Автоматично переходити далі</span>
          <input type="checkbox" checked={value.auto_advance} onChange={event=>onChange({auto_advance:event.target.checked})}/>
        </label>
        <label className="settings-toggle"><span>Звуки відповідей</span>
          <input type="checkbox" checked={value.sound_enabled} onChange={event=>onChange({sound_enabled:event.target.checked})}/>
        </label>
      </fieldset>
    </section>
    <section className="cabinet-setting-group">
      <h2>Оформлення</h2>
      <fieldset disabled={disabled} className="settings-fields">
        <SettingsSelect label="Тема" aria-label="Тема оформлення" value={value.color_scheme}
          onChange={event=>onChange({color_scheme:event.target.value as Preferences['color_scheme']})}>
          <option value="light">Світла</option><option value="dark">Темна</option><option value="system">Системна</option>
        </SettingsSelect>
        <SettingsSelect label="Розмір тексту" aria-label="Розмір тексту застосунку" value={value.text_size}
          onChange={event=>onChange({text_size:event.target.value as Preferences['text_size']})}>
          <option value="small">Малий</option><option value="standard">Стандартний</option><option value="large">Великий</option>
        </SettingsSelect>
      </fieldset>
    </section>
  </>;
}
