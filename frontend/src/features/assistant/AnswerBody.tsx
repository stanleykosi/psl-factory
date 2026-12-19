import { memo, type ReactNode } from 'react';

import { Table } from '@/components';

// A small, deliberately non-interactive text format. No HTML, link, image or action
// is ever taken from an answer. Only the separate server result can provide a link.
function words(line: string) {
  return line.split(/(\*\*[^*\n]+\*\*|\*[^*\n]+\*)/g).map((part, i) => {
    if (i % 2 === 0) return part;
    return part.startsWith('**') ? <strong key={i}>{part.slice(2, -2)}</strong> : <em key={i}>{part.slice(1, -1)}</em>;
  });
}

const bullet = /^\s*[-*•]\s+(.+)/;
const numbered = /^\s*(\d{1,4})[.)]\s+(.+)/;
const cells = (line: string) => line.trim().replace(/^\||\|$/g, '').split('|').map((cell) => cell.trim());
const tableRule = (line?: string) => line?.includes('|') && cells(line).every((cell) => /^:?-{3,}:?$/.test(cell));

export const AnswerBody = memo(function AnswerBody({ text, title }: { text: string; title?: string }) {
  const lines = text.split(/\r?\n/);
  const blocks: ReactNode[] = [];
  let table = 0;
  for (let index = 0; index < lines.length;) {
    const key = index;
    const line = lines[index++];
    if (!line.trim()) continue;
    if (line.includes('|') && tableRule(lines[index])) {
      const header = cells(line);
      const rows: { key: string; data: string[] }[] = [];
      let cursor = index + 1;
      while (cursor < lines.length && lines[cursor].includes('|')) {
        const data = cells(lines[cursor]);
        if (data.length !== header.length) break;
        rows.push({ key: String(cursor++), data });
      }
      const rules = cells(lines[index]);
      if (rows.length && header.length <= 20 && rules.length === header.length) {
        table += 1;
        blocks.push(
          <Table<{ key: string; data: string[] }>
            key={key}
            caption={(title || 'Figures in this answer') + ' · Table ' + table}
            rows={rows}
            rowKey={(row) => row.key}
            empty="No rows supplied"
            columns={header.map((title, i) => ({
              key: String(i),
              num: rules[i].endsWith(':') && !rules[i].startsWith(':'),
              header: title.replace(/\*\*/g, ''),
              cell: (row) => words(row.data[i]),
            }))}
          />,
        );
        index = cursor;
        continue;
      }
    }
    const order = numbered.exec(line);
    if (order || bullet.test(line)) {
      const items = [<li key={key}>{words(order?.[2] ?? bullet.exec(line)![1])}</li>];
      const pattern = order ? numbered : bullet;
      while (index < lines.length && pattern.test(lines[index])) {
        const match = pattern.exec(lines[index])!;
        items.push(<li key={index++} value={order ? Number(match[1]) : undefined}>{words(match[order ? 2 : 1])}</li>);
      }
      blocks.push(order ? <ol key={key} start={Number(order[1])}>{items}</ol> : <ul key={key}>{items}</ul>);
    } else if (/^#{1,6}\s+/.test(line)) {
      blocks.push(<h2 className="as-answer__heading" key={key}>{words(line.replace(/^#{1,6}\s+/, ''))}</h2>);
    } else {
      blocks.push(<p key={key}>{words(line)}</p>);
    }
  }
  return <div className="as-answer">{blocks}</div>;
});
