import { useEffect, useId, useRef, useState } from 'react';
import type { MouseEvent, RefObject } from 'react';
import { ChevronDown, ChevronsLeft, ChevronsRight, List, X } from 'lucide-react';
import { ruleLink } from '../theory';
import type { SectionDocument } from '../theory';

export function SignNavigation({ section, reader, toolbar, onJump }: {
  section: SectionDocument['section'];
  reader: RefObject<HTMLElement | null>;
  toolbar: RefObject<HTMLDivElement | null>;
  onJump: (locator: string) => void;
}) {
  const items = section.groups.flatMap(group => {
    const heading = section.blocks.find(block => block.kind === 'group' && block.group_code === group.code);
    const sign = section.blocks.find(block => block.kind === 'clause' && block.group_code === group.code);
    const image = sign?.illustrations?.find(item => item.status === 'approved' && item.url);
    return heading ? [{ ...group, locator: heading.locator, image: image?.url }] : [];
  });
  const [expanded, setExpanded] = useState(false);
  const [active, setActive] = useState(items[0]?.locator);
  const dialog = useRef<HTMLDialogElement>(null);
  const switcher = useRef<HTMLButtonElement>(null);
  const listId = useId();
  const dialogId = useId();

  useEffect(() => {
    const headings = section.blocks.filter(block => block.kind === 'group' && block.group_code)
      .map(block => ({ locator: block.locator, element: document.getElementById('rule-' + block.locator) }));
    const container = reader.current;
    const tools = toolbar.current;
    if (!container || !tools || !headings.length) return;
    const mobile = window.matchMedia('(max-width: 899px)');
    let frame = 0;
    function measure() {
      if (!container || !tools) return;
      const height = Math.ceil(tools.getBoundingClientRect().height);
      container.style.setProperty('--sign-toolbar-height', height + 'px');
      const readingLine = height + (mobile.matches ? switcher.current?.offsetHeight ?? 48 : 0) + 14;
      let locator = headings[0].locator;
      for (const heading of headings) {
        if (heading.element && heading.element.getBoundingClientRect().top <= readingLine) locator = heading.locator;
      }
      setActive(locator);
    }
    function schedule() {
      if (frame) return;
      frame = requestAnimationFrame(() => { frame = 0; measure(); });
    }
    function resized() {
      if (!mobile.matches) dialog.current?.close();
      schedule();
    }
    measure();
    const observer = new ResizeObserver(schedule);
    observer.observe(container);
    observer.observe(tools);
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', resized);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', resized);
    };
  }, [section, reader, toolbar]);

  function jump(event: MouseEvent<HTMLAnchorElement>, locator: string) {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    dialog.current?.close();
    onJump(locator);
  }

  function links() {
    return items.map(item => {
      const label = item.code + ' ' + item.title;
      return <a className="sign-nav-link" key={item.locator} href={ruleLink(section.number, item.locator)}
        aria-current={active === item.locator ? 'location' : undefined} aria-label={label}
        title={label} onClick={event => jump(event, item.locator)}>
        <span className="sign-nav-image">
          {item.image ? <img src={item.image} alt="" width={26} height={26} /> : item.code}
        </span>
        <span className="sign-nav-label">{label}</span>
      </a>;
    });
  }

  return <div className="sign-navigation" data-expanded={expanded}>
    <nav className="sign-nav-desktop" aria-label="Підрозділи дорожніх знаків">
      <button className="sign-nav-toggle" type="button" aria-controls={listId} aria-expanded={expanded}
        aria-label={expanded ? 'Згорнути назви підрозділів' : 'Розгорнути назви підрозділів'} onClick={() => setExpanded(!expanded)}>
        {expanded ? <ChevronsRight size={18} /> : <ChevronsLeft size={18} />}
      </button>
      <div id={listId} className="sign-nav-links">{links()}</div>
    </nav>
    <button className="sign-nav-mobile" ref={switcher} type="button" aria-haspopup="dialog"
      aria-controls={dialogId} onClick={() => dialog.current?.showModal()}>
      <List size={18} /> Розділи знаків <ChevronDown size={16} />
    </button>
    <dialog ref={dialog} id={dialogId} className="sign-nav-dialog" aria-labelledby={dialogId + '-title'}>
      <div className="sign-nav-dialog-header">
        <h2 id={dialogId + '-title'}>Розділи знаків</h2>
        <button type="button" aria-label="Закрити список розділів" onClick={() => dialog.current?.close()}><X size={20} /></button>
      </div>
      <nav className="sign-nav-links" aria-label="Підрозділи дорожніх знаків">{links()}</nav>
    </dialog>
  </div>;
}
