export type ThematicMaterial = {
  title:string;
  objective:string;
  sections:{heading:string;text:string;detail?:string}[];
  sources:{title:string;url:string}[];
};

export function ReviewThematicMaterial({material,brief=false,parentTitle}:{material:ThematicMaterial;brief?:boolean;parentTitle?:string}){
  const sections=<div className="review-thematic-sections">
    {material.sections.map((section,index)=><section className="review-theory-item" key={index}>
      {section.heading.trim()!==parentTitle&&<h2>{section.heading}</h2>}
      <p>{section.text}</p>
      {section.detail&&<p className="review-thematic-detail">{section.detail}</p>}
    </section>)}
  </div>;
  return <>
    <p className="cabinet-muted">{material.objective}</p>
    {brief?<details className="review-full-rule"><summary>Ключові поняття</summary>{sections}</details>:sections}
    <details className="review-theory-links">
      <summary>Джерело та повний матеріал</summary>
      <ul>{material.sources.map(source=><li key={source.url}>
        <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>
      </li>)}</ul>
    </details>
  </>;
}
