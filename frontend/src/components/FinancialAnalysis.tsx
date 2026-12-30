import { useState } from "react";
import { BarChart, Bar, XAxis, YAxis, Tooltip, Legend, ResponsiveContainer, LineChart, Line } from "recharts";
import { api } from "../api/client";
import { runJob, useApi } from "../api/useApi";
import type { FinancialAxis, FinancialReport, FinancialScore } from "../api/types";
import { MoreNumbers } from "./Conclusion";
import { FairValueConclusion, FairValueDetails } from "./FairValueView";
import { Card, Notice, Loading, ErrorBox, Stat } from "./ui";

const income={revenue:"매출",gross_profit:"매출총이익",operating_income:"영업이익",net_income:"순이익",diluted_eps:"희석 EPS ($)",research_expense:"연구개발비"};
const balance={total_assets:"총자산",total_liabilities:"총부채",equity:"자기자본",current_assets:"유동자산",current_liabilities:"유동부채",cash_equivalents:"현금 및 현금성자산",shares_outstanding:"기말 주식 수 (백만 주)"};
const cash={operating_cash_flow:"영업현금흐름",capex:"설비투자",investing_cash_flow:"투자현금흐름",financing_cash_flow:"재무현금흐름",dividends_paid:"배당 지급",share_repurchases:"자사주 매입"};
const metrics={revenue_growth:"매출 성장률",operating_income_growth:"영업이익 성장률",diluted_eps_growth:"희석 EPS 성장률",operating_margin:"영업이익률",roe:"ROE",roa:"ROA",debt_ratio:"부채비율",current_ratio:"유동비율",fcf:"FCF",fcf_margin:"FCF 마진",per:"PER",pbr:"PBR",p_fcf:"P/FCF"};
const tabs:Record<string,Record<string,string>>={"핵심 지표":metrics,"손익계산서":income,"재무상태표":balance,"현금흐름표":cash};
const labels:Record<string,string>={...income,...balance,...cash,...metrics};
const colors=["#218579","#507bd8","#cf8233"];
const charts=[["연간 실적", "revenue","operating_income","net_income"],["수익성 (%)","operating_margin","roe"],["재무 구조","total_assets","total_liabilities","equity"],["현금 창출","operating_cash_flow","fcf"]];

const scoreLabels:Record<string,string>={...metrics,fcf_persistence:"FCF 지속성"};
const areaLabels:Record<string,string>={growth:"성장",profitability:"수익성",stability:"안정성",cash:"현금",price:"가격"};

function AxisStat({label,axis,showAreas=false}:{label:string;axis:FinancialAxis;showAreas?:boolean}){
 return <Stat label={label} value={axis.score===null?"보류":axis.score+"점"} hint={<>
  충족도 {axis.coverage}%{axis.held_reasons.length>0&&" · "+axis.held_reasons.join(", ")}
  {axis.missing.length>0&&<div>누락: {axis.missing.map(k=>scoreLabels[k]).join(", ")}</div>}
  {showAreas&&<div>{Object.entries(axis.areas).map(([k,v])=>areaLabels[k]+" "+(v??"—")).join(" · ")}</div>}
 </>}/>;
}

function ScoreView({score,compact}:{score:FinancialScore;compact:boolean}){
 return <div style={{margin:"12px 0"}}>
  <div className="grid-2">
   <AxisStat label="품질 (100점 만점)" axis={score.quality} showAreas/>
   <AxisStat label="가격 매력 (100점 만점, 높을수록 배수가 낮음)" axis={score.price}/>
  </div>
  <div style={{margin:"8px 0"}}>
   {score.strengths.map(x=><div key={x}>강점 · {x}</div>)}
   {score.risks.map(x=><div key={x}>위험 · {x}</div>)}
  </div>
  <p className="muted small">업종 차이를 반영하지 않은 자체 기준이며 성과로 검증되지 않았습니다. 매매 신호가 아닙니다.</p>
  {!compact&&<details><summary>지표별 점수</summary>
   <div style={{overflowX:"auto"}}><table className="table"><thead><tr><th>지표</th><th>영역</th><th className="num">배점</th><th className="num">점수</th><th>비고</th></tr></thead>
   <tbody>{score.items.map(x=><tr key={x.key}><td>{scoreLabels[x.key]}</td><td>{areaLabels[x.area]}</td><td className="num">{x.weight}</td><td className="num">{x.score??"—"}</td><td>{x.note}</td></tr>)}</tbody></table></div>
  </details>}
 </div>;
}

const priceSources={massive:"Massive 전일 종가",manual:"직접 입력",demo:"데모(합성)",daily_bar:"일봉 종가"} as const;

export function FinancialView({data,raw=false,compact=false}:{data:FinancialReport;raw?:boolean;compact?:boolean}){
 const [tab,setTab]=useState(raw?"손익계산서":"핵심 지표");
 const [chart,setChart]=useState(0);
 const rows=data.years;
 const series=rows.slice().reverse().map(y=>{
  const point:Record<string,string|number|null>={end:y.end};
  for(const key of charts[chart].slice(1)){
   const v=y.values[key]??y.metrics[key];
   point[key]=v==null?null:Number(v)/(chart===1?1:1e6);
  }
  return point;
 });
 const head=<>
  <h3>{data.name} · {data.ticker}</h3>
 </>;
 const statements=<div>
  <p className="muted small">{data.industry} · SEC 10-K · {rows.length}개년 · 갱신 {data.updated.slice(0,10)} (UTC)</p>
  {data.warnings.map(w=><Notice key={w} tone="warn">{w}</Notice>)}
  {data.summary.map(x=><div key={x}>{x}</div>)}
  {!raw&&<ScoreView score={data.score} compact={compact}/>}
  {!compact && <>
    <div className="chips">{charts.map(([name],i)=><button className={"chip"+(chart===i?" active":"")} key={name} onClick={()=>setChart(i)}>{name}</button>)}</div>
    <p className="small muted">{chart===1?"단위 %":"단위 백만 USD"}</p>
    <ResponsiveContainer width="100%" height={250}>
     {chart===1?<LineChart data={series}><XAxis dataKey="end"/><YAxis width={75}/><Tooltip/><Legend/>{charts[chart].slice(1).map((k,i)=><Line key={k} dataKey={k} name={labels[k]} stroke={colors[i]}/>)}</LineChart>:
      <BarChart data={series}><XAxis dataKey="end"/><YAxis width={85}/><Tooltip/><Legend/>{charts[chart].slice(1).map((k,i)=><Bar key={k} dataKey={k} name={labels[k]} fill={colors[i]}/>)}</BarChart>}
    </ResponsiveContainer>
  </>}
  <div className="chips">{Object.keys(tabs).map(t=><button key={t} className={"chip"+(tab===t?" active":"")} onClick={()=>setTab(t)}>{t}</button>)}</div>
  <p className="muted small">금액은 백만 USD · 결산일을 누르면 원문으로 이동합니다. — 는 미공시 또는 계산 보류입니다.</p>
  <div style={{overflowX:"auto"}}><table className="table" style={{whiteSpace:"nowrap"}}><thead><tr><th>항목</th>{rows.map(y=><th key={y.end} className="num"><a href={y.url} target="_blank" rel="noreferrer">{y.end} ↗</a><div className="muted small">공시 {y.filed}</div></th>)}</tr></thead>
  <tbody>{Object.entries(tabs[tab]).map(([key,label])=><tr key={key}><td>{label}</td>{rows.map(y=>{
    const value=y.values[key]??y.metrics[key];
    const multiple=["per","pbr","p_fcf"].includes(key);
    const percent=key in metrics && key!=="fcf" && !multiple;
    const amount=key!=="diluted_eps"&&!percent&&!multiple;
    return <td className="num" key={y.end} title={y.sources[key]}>{value==null?(y.states[key]??"—"):(Number(value)/(amount?1e6:1)).toLocaleString("ko-KR",{maximumFractionDigits:2})+(multiple?"배":percent?"%":"")}</td>;
  })}</tr>)}</tbody></table></div>
  {rows.map(y=>y.issues.length>0&&<Notice key={y.end} tone="warn">{y.end} · {y.issues.join(", ")}</Notice>)}
  <p className="small muted">배수는 최신 연간 실적 및 기말 주식 수 기준 추정치입니다. {data.price_date && ("주가 $"+data.price+" ("+data.price_date+(data.price_source ? ", "+priceSources[data.price_source] : "")+").")} 주식분할이나 발행 주식 수 변동이 반영되지 않을 수 있습니다.</p>
 </div>;
 return raw?<>{head}{statements}</>:<>{head}<FairValueConclusion data={data.fair_value}/>
  <MoreNumbers>
   <FairValueDetails data={data.fair_value}/>
   <MoreNumbers title="재무제표와 점수">{statements}</MoreNumbers>
  </MoreNumbers></>;
}

export default function FinancialAnalysis({ticker}:{ticker:string}){
 const state=useApi(()=>api.financials(ticker),ticker);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState("");
 async function refresh(){
  if(!window.confirm(ticker+" 한 종목의 기업 식별자와 설정한 연락 이메일을 SEC에 보냅니다. 재무제표를 갱신할까요?"))return;
  setBusy(true);setError("");
  try{
   const job=await runJob(()=>api.refreshFinancials(ticker),api.job,()=>{});
   if(job.status==="failed")setError(job.error??"SEC 갱신 실패");
   else await state.reload();
  }catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 return <Card title={ticker+" · 재무 분석"}>
 <button className="btn btn-primary" disabled={busy} onClick={refresh}>{busy?"SEC 조회 중…":"재무 갱신 (SEC)"}</button>
 {error&&<Notice tone="bad">{error}</Notice>}
 {state.error&&<ErrorBox error={state.error} onRetry={state.reload}/>}
 {state.loading?<Loading/>:state.data?<FinancialView data={state.data}/>:<p>저장된 연간 자료가 없습니다. 미국 일반 기업의 10-K를 종목별로 갱신할 수 있습니다.</p>}
 </Card>;
}
