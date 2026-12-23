import './hub.css';

/** The short list both reports open with: what is missing, what the report does instead and who supplies it. */
export function NotIn({ items }: { items: { key: string; what: string; instead: string; who: string }[] }) {
  return <div className="mh-notin">
    <p className="mh-label">What’s not in yet</p>
    <ul>{items.map(item => <li key={item.key}><strong>{item.what}</strong><span>{item.instead}</span><small>{item.who} supplies it</small></li>)}</ul>
  </div>;
}
