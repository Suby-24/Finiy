import { useEffect, useState } from "react";
import { ApiFailure, api } from "../api/client";
import type { ImportPreview, StoredBalance } from "../api/types";
import { useApi } from "../api/useApi";
import { Badge, Card, ErrorBox, IssueList, Loading, Notice, PageHeader } from "../components/ui";
import { formatDateTime, formatUsd, n, today } from "../lib/format";

const MAX_CSV_BYTES = 256 * 1024;
const CHANGE_LABEL = {
  unchanged: ["변동 없음", "neutral"],
  changed: ["변경", "info"],
  added: ["추가", "good"],
  removed: ["제거", "bad"],
} as const;

type Row = { ticker: string; quantity: string; average_cost: string };
type PreviewResult = { preview: ImportPreview; preview_id: string | null };

export default function Balance() {
  const state = useApi(api.balance);
  const [mode, setMode] = useState<"csv" | "edit">("csv");
  const [result, setResult] = useState<PreviewResult>();
  const [error, setError] = useState<ApiFailure>();
  const [saved, setSaved] = useState<string>();

  const onPreview = (r: PreviewResult) => {
    setResult(r);
    setSaved(undefined);
    setError(undefined);
  };
  const invalidate = () => setResult(undefined);

  const balance = state.data?.balance ?? null;
  return (
    <>
      <PageHeader title="잔고 · CSV 가져오기" subtitle="현재 잔고 1개를 저장합니다. CSV 가져오기와 직접 편집 모두 미리보기 후 확인을 거쳐 전체 교체됩니다." />
      {saved && <Notice tone="info"><span className="success">저장했습니다.</span> {saved}</Notice>}

      <div className="grid-2">
        <Card title="현재 저장된 잔고" extra={balance && <span className="muted small">저장 {formatDateTime(balance.updated_at)}</span>}>
          {state.loading && !state.data ? <Loading /> : state.error ? <ErrorBox error={state.error} onRetry={state.reload} /> : <CurrentBalance balance={balance} />}
        </Card>

        <Card title="1. 새 잔고 입력">
          <div className="tabs" role="tablist">
            <button className={`tab${mode === "csv" ? " active" : ""}`} onClick={() => { setMode("csv"); invalidate(); }}>CSV 가져오기</button>
            <button className={`tab${mode === "edit" ? " active" : ""}`} onClick={() => { setMode("edit"); invalidate(); }}>직접 편집</button>
          </div>
          {mode === "csv" ? (
            <CsvInput onPreview={onPreview} onError={setError} onChange={invalidate} />
          ) : (
            <DirectEdit balance={balance} onPreview={onPreview} onError={setError} onChange={invalidate} />
          )}
          <p className="muted small">두 방식 모두 같은 미리보기 → 확인 → 전체 교체 저장 단계를 거칩니다. 저장 전 기존 상태가 자동 백업됩니다.</p>
        </Card>
      </div>

      {error && <ErrorBox error={error} />}
      {result && (
        <PreviewAndSave
          result={result}
          onSaved={(b) => {
            setResult(undefined);
            setSaved(`${b.holdings.length}개 종목, 현금 ${formatUsd(n(b.cash))}, 기준일 ${b.balance_date}`);
            void state.reload();
          }}
        />
      )}
    </>
  );
}

function CurrentBalance({ balance }: { balance: StoredBalance | null }) {
  if (!balance) return <p className="muted">저장된 잔고가 없습니다. 오른쪽에서 입력하세요.</p>;
  return (
    <>
      <dl className="kv">
        <dt>잔고 기준일</dt>
        <dd>{balance.balance_date}</dd>
        <dt>현금</dt>
        <dd>{formatUsd(n(balance.cash))}</dd>
        <dt>보유 종목</dt>
        <dd>{balance.holdings.length}개</dd>
      </dl>
      <table className="table compact">
        <thead><tr><th>종목</th><th className="num">수량</th><th className="num">평균 매수가</th></tr></thead>
        <tbody>
          {balance.holdings.map((h) => (
            <tr key={h.ticker}>
              <td className="ticker">{h.ticker}</td>
              <td className="num">{h.quantity}</td>
              <td className="num">{formatUsd(n(h.average_cost))}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

interface InputProps {
  onPreview: (r: PreviewResult) => void;
  onError: (e: ApiFailure | undefined) => void;
  onChange: () => void;
}

function CashDate({ cash, date, setCash, setDate }: { cash: string; date: string; setCash: (v: string) => void; setDate: (v: string) => void }) {
  return (
    <div className="form-row">
      <label>
        현금 (USD)
        <input type="text" inputMode="decimal" placeholder="예: 1500.00" value={cash} onChange={(e) => setCash(e.target.value)} />
      </label>
      <label>
        잔고 기준일
        <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
      </label>
    </div>
  );
}

function CsvInput({ onPreview, onError, onChange }: InputProps) {
  const [csvText, setCsvText] = useState<string>();
  const [fileName, setFileName] = useState<string>();
  const [cash, setCash] = useState("");
  const [date, setDate] = useState(today());
  const [busy, setBusy] = useState(false);

  const pick = async (file: File | undefined) => {
    onChange();
    onError(undefined);
    if (!file) return;
    if (file.size > MAX_CSV_BYTES) {
      onError(new ApiFailure(0, "too_large", "CSV 파일이 너무 큽니다 (최대 256KB)."));
      return;
    }
    setFileName(file.name);
    setCsvText(await file.text());
  };

  const preview = async () => {
    if (csvText === undefined) return;
    setBusy(true);
    try {
      onPreview(await api.previewCsv(csvText, cash, date));
    } catch (e) {
      onError(e as ApiFailure);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <label className="dropzone">
        <div className="dropzone-icon">⇪</div>
        <div>{fileName ?? "CSV 파일을 선택하세요"}</div>
        <div className="muted small">헤더 고정: <code>ticker,quantity,average_cost</code></div>
        <input type="file" accept=".csv,text/csv" onChange={(e) => void pick(e.target.files?.[0])} />
      </label>
      <CashDate cash={cash} date={date} setCash={(v) => { setCash(v); onChange(); }} setDate={(v) => { setDate(v); onChange(); }} />
      <button className="btn btn-primary" disabled={busy || csvText === undefined} onClick={preview}>미리보기</button>
    </>
  );
}

function DirectEdit({ balance, onPreview, onError, onChange }: InputProps & { balance: StoredBalance | null }) {
  const [rows, setRows] = useState<Row[]>([]);
  const [cash, setCash] = useState("");
  const [date, setDate] = useState(today());
  const [busy, setBusy] = useState(false);
  const [rowErrors, setRowErrors] = useState<Record<number, string>>({});

  useEffect(() => {
    setRows(balance ? balance.holdings.map((h) => ({ ...h })) : [{ ticker: "", quantity: "", average_cost: "" }]);
    setCash(balance?.cash ?? "");
    setDate(balance?.balance_date ?? today());
  }, [balance]);

  const edit = (index: number, key: keyof Row, value: string) => {
    setRows(rows.map((r, i) => (i === index ? { ...r, [key]: value } : r)));
    onChange();
  };

  const preview = async () => {
    setBusy(true);
    try {
      const result = await api.previewManual(cash, date, rows);
      const errors: Record<number, string> = {};
      for (const issue of result.preview.errors) if (issue.row) errors[issue.row] = issue.message;
      setRowErrors(errors);
      onPreview(result);
    } catch (e) {
      onError(e as ApiFailure);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <table className="table compact">
        <thead><tr><th>종목</th><th className="num">수량</th><th className="num">평균 매수가 (USD)</th><th /></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className={rowErrors[i + 1] ? "row-error" : ""}>
              <td><input className="cell-input text" value={r.ticker} placeholder="예: AAPL" onChange={(e) => edit(i, "ticker", e.target.value)} /></td>
              <td>
                <input className="cell-input" value={r.quantity} inputMode="decimal" onChange={(e) => edit(i, "quantity", e.target.value)} />
                {rowErrors[i + 1] && <div className="field-error">{rowErrors[i + 1]}</div>}
              </td>
              <td><input className="cell-input" value={r.average_cost} inputMode="decimal" onChange={(e) => edit(i, "average_cost", e.target.value)} /></td>
              <td className="num"><button className="link-btn" onClick={() => { setRows(rows.filter((_, k) => k !== i)); onChange(); }}>삭제</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <button className="link-btn" onClick={() => { setRows([...rows, { ticker: "", quantity: "", average_cost: "" }]); onChange(); }}>+ 종목 추가</button>
      <CashDate cash={cash} date={date} setCash={(v) => { setCash(v); onChange(); }} setDate={(v) => { setDate(v); onChange(); }} />
      <button className="btn btn-primary" disabled={busy} onClick={preview}>미리보기</button>
    </>
  );
}

function PreviewAndSave({ result, onSaved }: { result: PreviewResult; onSaved: (b: StoredBalance) => void }) {
  const { preview, preview_id } = result;
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiFailure>();
  const removed = preview.changes.filter((c) => c.change === "removed");

  const save = async () => {
    if (!preview_id) return;
    setBusy(true);
    try {
      onSaved((await api.commitBalance(preview_id)).balance);
    } catch (e) {
      const failure = e as ApiFailure;
      setError(
        ["stale_preview", "preview_expired", "preview_not_found"].includes(failure.code)
          ? new ApiFailure(failure.status, failure.code, "미리보기 이후 상태가 바뀌었거나 만료되었습니다. 다시 미리보기하세요.")
          : failure,
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Card title="2. 미리보기" extra={<Badge tone="warn">아직 저장되지 않음</Badge>}>
        <IssueList issues={preview.errors} />
        {preview.errors.length > 0 && <p className="muted small">오류를 고친 뒤 다시 미리보기하세요. 오류가 있으면 저장할 수 없습니다.</p>}
        {preview.balance && (
          <>
            <table className="table">
              <thead><tr><th>종목</th><th>변경</th><th>현재 (수량 @ 평균 매수가)</th><th>저장 후</th></tr></thead>
              <tbody>
                {preview.changes.map((c) => (
                  <tr key={c.ticker} className={c.change === "removed" ? "row-removed" : ""}>
                    <td className="ticker">{c.ticker}</td>
                    <td><Badge tone={CHANGE_LABEL[c.change][1]}>{CHANGE_LABEL[c.change][0]}</Badge></td>
                    <td>{c.old_quantity ? `${c.old_quantity} @ ${formatUsd(n(c.old_average_cost))}` : "—"}</td>
                    <td>{c.new_quantity ? `${c.new_quantity} @ ${formatUsd(n(c.new_average_cost))}` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p>
              현금 {preview.old_cash !== null ? `${formatUsd(n(preview.old_cash))} → ` : ""}
              <strong>{formatUsd(n(preview.balance.cash))}</strong> · 잔고 기준일 <strong>{preview.balance.balance_date}</strong>
            </p>
            <IssueList issues={preview.warnings} tone="warn" />
          </>
        )}
      </Card>

      {preview_id && (
        <Card title="3. 확인 후 저장">
          <p>저장하면 현재 잔고 전체가 교체되며, 저장 직전 상태가 자동으로 백업됩니다.{removed.length > 0 && ` ${removed.map((c) => c.ticker).join(", ")}은(는) 제거됩니다.`}</p>
          {error && <ErrorBox error={error} />}
          <div className="confirm-row">
            <label className="checkbox">
              <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} /> 위 변경 내용을 확인했습니다
            </label>
            <button className="btn btn-danger" disabled={!confirmed || busy} onClick={save}>잔고 교체 저장</button>
          </div>
        </Card>
      )}
    </>
  );
}
