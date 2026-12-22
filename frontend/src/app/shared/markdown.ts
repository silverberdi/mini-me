function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function renderInline(raw: string): string {
  const escaped = escapeHtml(raw);
  const codeSpans: string[] = [];
  let text = escaped.replace(/`([^`]+)`/g, (_m, code: string) => {
    const idx = codeSpans.length;
    codeSpans.push(
      `<code class="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[0.85em] text-sky-300">${code}</code>`
    );
    return `\u0000CODE${idx}\u0000`;
  });

  text = text.replace(
    /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    '<a href="$2" target="_blank" rel="noopener noreferrer" class="text-sky-400 underline hover:text-sky-300">$1</a>'
  );
  text = text.replace(/\*\*([^*]+)\*\*/g, '<strong class="font-semibold text-white">$1</strong>');
  text = text.replace(/(^|[^*])\*([^*]+)\*(?!\*)/g, '$1<em class="italic text-slate-200">$2</em>');

  return text.replace(/\u0000CODE(\d+)\u0000/g, (_m, idx: string) => codeSpans[Number(idx)] ?? '');
}

export function renderMarkdownToHtml(markdown: string | null | undefined): string {
  const source = (markdown ?? '').replace(/\r\n?/g, '\n').trim();
  if (!source) {
    return '<p class="text-slate-400 italic">Este issue no tiene descripción detallada registrada.</p>';
  }

  const lines = source.split('\n');
  const out: string[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Fenced code block
    const fenceMatch = line.match(/^```(\S*)\s*$/);
    if (fenceMatch) {
      const lang = escapeHtml(fenceMatch[1] || '');
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && !/^```\s*$/.test(lines[i])) {
        codeLines.push(escapeHtml(lines[i]));
        i++;
      }
      if (i < lines.length) i++;
      const badge = lang
        ? `<div class="border-b border-slate-800 px-3 py-1 text-[10px] font-mono uppercase tracking-wider text-slate-400">${lang}</div>`
        : '';
      out.push(
        `<div class="my-3 overflow-hidden rounded-xl border border-slate-800 bg-slate-950">${badge}<pre class="overflow-x-auto p-3 text-xs font-mono leading-relaxed text-slate-200"><code>${codeLines.join('\n')}</code></pre></div>`
      );
      continue;
    }

    if (!line.trim()) {
      i++;
      continue;
    }

    if (/^---+$/.test(line.trim())) {
      out.push('<hr class="my-3 border-slate-800" />');
      i++;
      continue;
    }

    const headingMatch = line.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const cls =
        level === 1
          ? 'text-base font-bold text-white mt-4 mb-2'
          : level === 2
            ? 'text-sm font-bold text-white mt-4 mb-1.5'
            : 'text-xs font-bold uppercase tracking-wide text-sky-300 mt-3 mb-1';
      out.push(`<h${level + 1} class="${cls}">${renderInline(headingMatch[2])}</h${level + 1}>`);
      i++;
      continue;
    }

    if (line.startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].startsWith('>')) {
        quoteLines.push(renderInline(lines[i].replace(/^>\s?/, '')));
        i++;
      }
      out.push(
        `<blockquote class="my-2 border-l-2 border-sky-500/50 pl-3 text-slate-300 italic">${quoteLines.join('<br />')}</blockquote>`
      );
      continue;
    }

    if (/^\s*[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        const itemText = lines[i].replace(/^\s*[-*]\s+/, '');
        const checkMatch = itemText.match(/^\[([ xX])\]\s+(.*)$/);
        if (checkMatch) {
          const checked = checkMatch[1].toLowerCase() === 'x';
          const icon = checked ? '☑' : '☐';
          items.push(
            `<li class="flex items-start gap-2"><span class="font-mono text-sky-400">${icon}</span><span>${renderInline(checkMatch[2])}</span></li>`
          );
        } else {
          items.push(`<li>${renderInline(itemText)}</li>`);
        }
        i++;
      }
      out.push(`<ul class="my-2 list-disc pl-5 space-y-1 text-slate-200">${items.join('')}</ul>`);
      continue;
    }

    if (/^\s*\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(`<li>${renderInline(lines[i].replace(/^\s*\d+\.\s+/, ''))}</li>`);
        i++;
      }
      out.push(`<ol class="my-2 list-decimal pl-5 space-y-1 text-slate-200">${items.join('')}</ol>`);
      continue;
    }

    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(```|#{1,4}\s|>\s?|---+$|\s*[-*]\s+|\s*\d+\.\s+)/.test(lines[i])
    ) {
      paraLines.push(renderInline(lines[i]));
      i++;
    }
    out.push(`<p class="my-2 leading-relaxed text-slate-200">${paraLines.join('<br />')}</p>`);
  }

  return out.join('\n');
}
