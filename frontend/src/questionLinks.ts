export function questionLink(sourceKey:string){return `#question/${encodeURIComponent(sourceKey).replace(/%3A/gi,':')}`;}
export function questionFromHash(hash=location.hash):string|null{
 if(!hash.startsWith('#question/'))return null;
 try{return decodeURIComponent(hash.slice('#question/'.length));}catch{return '';}
}
