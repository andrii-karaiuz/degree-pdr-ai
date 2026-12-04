import rules from '../../shared/ukrainian-phone.json';

export function normalizePhone(value:string,optional=false):string {
  value=value.trim();
  if(!value){if(optional)return '';throw new Error(rules.errors.required);}
  if(value.length>64||!new RegExp(rules.allowedCharacters).test(value))throw new Error(rules.errors.characters);
  const compact=value.replace(new RegExp(rules.separators,'g'),'');
  let digits:string;
  if(compact.startsWith('+380'))digits=compact.slice(1);
  else if(compact.startsWith('380'))digits=compact;
  else if(compact.startsWith('0'))digits='38'+compact;
  else throw new Error(rules.errors.format);
  if(!/^[0-9]+$/.test(digits))throw new Error(rules.errors.format);
  if(digits.length!==12)throw new Error(rules.errors.length);
  if(!new RegExp(rules.mobilePattern).test(digits.slice(3)))throw new Error(rules.errors.mobile);
  return '+'+digits;
}

export function phoneInput(value:string){
  try{return {number:normalizePhone(value,true),error:''};}
  catch(error){return {number:'',error:(error as Error).message};}
}

export function phoneNationalDigits(value:string):string {
  value=value.trim();
  if(!value)return '';
  if(!new RegExp(rules.allowedCharacters).test(value))throw new Error(rules.errors.characters);
  const compact=value.replace(new RegExp(rules.separators,'g'),'');
  let digits=compact;
  if(compact.startsWith('+')){
    if(!compact.startsWith('+380'))throw new Error('Підтримуються лише українські номери +380.');
    digits=compact.slice(4);
  }else if(compact.startsWith('380')&&compact.length>9)digits=compact.slice(3);
  else if(compact.startsWith('0')&&compact.length===10)digits=compact.slice(1);
  if(!/^[0-9]*$/.test(digits))throw new Error(rules.errors.characters);
  if(digits.length>9)throw new Error('Введіть 9 цифр після +380.');
  return digits;
}

export function phoneDisplayDigits(value:string){
  try{return phoneNationalDigits(value);}catch{return '';}
}
