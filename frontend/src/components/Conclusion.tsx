import type { ReactNode } from "react";

/** One conclusion and a few labelled lines of evidence, used at the top of both analyses. */
export function Conclusion({ headline, children, rows, note }: {
  headline: string;
  children?: ReactNode;
  rows: [label: string, text: ReactNode][];
  note: string;
}) {
  return (
    <div className="conclusion">
      <p className="conclusion-head">{headline}</p>
      {children}
      <dl>
        {rows.map(([label, text]) => (
          <div key={label}><dt>{label}</dt><dd>{text}</dd></div>
        ))}
      </dl>
      <p className="muted small">{note}</p>
    </div>
  );
}

export function MoreNumbers({ title = "자세한 수치", children }: { title?: string; children: ReactNode }) {
  return <details className="more"><summary>{title}</summary><div>{children}</div></details>;
}
