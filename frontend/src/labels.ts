const plural = new Intl.PluralRules('uk-UA');
export function questionWord(count: number) { return plural.select(count) === 'many' ? 'запитань' : 'запитання'; }
export function topicWord(count: number) { const form = plural.select(count); return form === 'one' ? 'тема' : form === 'few' ? 'теми' : 'тем'; }
