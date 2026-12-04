import {describe,it,expect} from 'vitest';
import {learnerCopy,sourceMetadata} from '../explanationCopy';

describe('Learner copy without editorial scaffolding',()=>{
 it.each(['ПДР · 5.3','ПДР · n1382','ПДР · п1382','ПДР України: пункти, зазначені в поясненні'])('omits only known technical title %s',title=>{
  expect(sourceMetadata(title,'Конкретний пункт 12.6 «ґ».')).toEqual({title:'',section:'Конкретний пункт 12.6 «ґ».'});
 });
 it('retains actual normative references and professional source titles',()=>{
  for(const title of ['Пункт 12.6 «ґ» ПДР України','Ford: посібник з експлуатації','Дорожній знак 5.3'])expect(sourceMetadata(title,'Сторінки PDF: 43').title).toBe(title);
 });
 it('removes both historical import templates, retaining genuine pages and clauses',()=>{
  for(const section of ['Правило, умови застосування та наявні відмінності від формулювання тесту пояснені в погодженому тексті.','Джерело, наведене для запитання 33:149; норми та умови зазначені у погодженому поясненні'])expect(sourceMetadata('Source',section).section).toBe('');
  expect(sourceMetadata('Source','Стаття 53, частина друга').section).toBe('Стаття 53, частина друга');
 });
 it('keeps unique sentences and note text; removes only an exact audited overlap when the approved counterpart exists',()=>{
  const note='Рівно п’ять років задовольняє цю вимогу.';
  const repeat='Запам’ятати потрібно точну норму: стаж не менше п’яти років, а не обов’язково більше п’яти.';
  const text='Згідно з п. 21.3 ПДР. Усі три умови обов’язкові. '+repeat;
  expect(learnerCopy(text,note)).toBe('Згідно з п. 21.3 ПДР. Усі три умови обов’язкові.');
  expect(learnerCopy(text)).toBe(text);expect(note).toBe('Рівно п’ять років задовольняє цю вимогу.');
 });
 it('does not merge similar but distinct statements or change figures/exceptions',()=>{
  const text='У тесті 110 км/год.\n\nНа автомагістралі — 130 км/год.\n\nВиняток для водія зі стажем до двох років.';
  expect(learnerCopy(text,'На іншій дорозі — 90 км/год.')).toBe(text);
 });
 it('omits only identical paragraphs already displayed in the note or main text',()=>{
  expect(learnerCopy('Унікальне пояснення.\n\nДубль.\n\nДубль.\n\nТочна примітка.','Точна примітка.')).toBe('Унікальне пояснення.\n\nДубль.');
 });
});
