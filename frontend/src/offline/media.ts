import {useEffect,useState} from 'react';
import {loadMedia} from './storage';
import type {Pack} from './storage';

export function useMedia(pack:Pack,paths:string[]){
  const [links,setLinks]=useState<Record<string,string>>({});
  const signature=paths.join('|');
  useEffect(()=>{
    let alive=true;
    const created:string[]=[];
    setLinks({});
    void Promise.all(signature.split('|').filter(Boolean).map(async url=>{
      const digest=pack.content.assets[url];
      const blob=digest?await loadMedia(digest):undefined;
      if(!alive||!blob)return;
      const object=URL.createObjectURL(blob);
      created.push(object);
      setLinks(current=>({...current,[url]:object}));
    })).catch(()=>undefined);
    return()=>{alive=false;for(const url of created)URL.revokeObjectURL(url);};
  },[pack,signature]);
  return links;
}
