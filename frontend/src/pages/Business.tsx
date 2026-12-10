import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";

type Row = Record<string, string | number | null>;
type Page = { items: Row[]; total: number };
type Summary = {
  source_type: string;
  reference_date: string;
  counts: Record<string, number>;
};
const columns = {
  suppliers: {
    supplier_id: "Supplier ID",
    name: "Name",
    region: "Region",
    status: "Status",
    approved_products: "Approved products",
  },
  "purchase-orders": {
    po_id: "Purchase order",
    supplier_id: "Supplier",
    order_date: "Ordered",
    status: "Status",
    ordered_qty: "Units",
    destinations: "Destinations",
  },
  shipments: {
    shipment_id: "Shipment",
    po_id: "Purchase order",
    supplier_id: "Supplier",
    warehouse_id: "Destination",
    shipped_qty: "Units",
    current_eta: "Expected arrival",
    status: "Status",
  },
  inventory: {
    sku_id: "SKU",
    product_name: "Product",
    warehouse_id: "Warehouse",
    on_hand: "On hand",
    reserved: "Reserved",
    available: "Available",
    safety_stock: "Safety stock",
  },
};
function useData<T>(path: string) {
  return useQuery({
    staleTime: 30_000,
    queryKey: ["business", path],
    queryFn: async ({ signal }) => {
      const response = await fetch("/api/v1/" + path, { signal });
      if (!response.ok) throw new Error("Could not load records");
      return (await response.json()) as T;
    },
  });
}
export function Overview() {
  const query = useData<Summary>("dataset/summary");
  if (!query.data) return <State error={query.isError} />;
  const { reference_date, counts } = query.data;
  return (
    <section>
      <small>
        {query.data.source_type} · {reference_date}
      </small>
      <h2>Dataset overview</h2>
      <dl className="metrics">
        {[
          ["Suppliers", "suppliers"],
          ["SKUs", "products"],
          ["Warehouses", "warehouses"],
          ["Purchase orders", "purchase_orders"],
        ].map(([label, key]) => (
          <div key={key}>
            <dt>{label}</dt>
            <dd>{counts[key]}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

type DashboardData = {
  open_purchase_orders: number;
  delayed_shipments: number;
  ordered_value: string;
  received_goods_value: string;
  operational_version: number;
  effective_business_date: string;
  data_freshness: string;
};

export function Dashboard() {
  const query = useData<DashboardData>("dashboard");
  if (!query.data) return <State error={query.isError} />;
  const metrics = [
    ["Open purchase orders", query.data.open_purchase_orders],
    ["Delayed shipments", query.data.delayed_shipments],
    ["Ordered value (INR)", query.data.ordered_value],
    ["Received value (INR)", query.data.received_goods_value],
  ];
  return (
    <section>
      <small>
        Business date {query.data.effective_business_date} · {query.data.data_freshness} · operational version {query.data.operational_version}
      </small>
      <h2>Operational intelligence</h2>
      <dl className="metrics">
        {metrics.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

type Risk = { risk_id: string; sku_id: string; warehouse_id: string; score: number; severity: string; first_shortage_date: string | null };

type Performance = { otif_percent: number|null; otif_denominator: number; overdue_lines:number; outstanding_quantity:number; average_lead_time_days:number|null; median_lead_time_days:number|null; ordered_value:number; period:{start:string;end:string} };
const money = (value: number) => new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR",maximumFractionDigits:0}).format(value);
function SupplierPerformance({id}:{id:string}){
  const q=useData<Performance>("suppliers/"+encodeURIComponent(id)+"/performance");
  const m=q.data;
  return <section><h2>Supplier performance</h2>{m?.period ? <><small>Order lines due {m.period.start} – {m.period.end}</small>
    <dl className="metrics">{Object.entries({"On time and in full":m.otif_percent==null?"Insufficient history":m.otif_percent.toFixed(1)+"%", "Completed lines":m.otif_denominator,"Overdue lines":m.overdue_lines,"Outstanding units":m.outstanding_quantity,"Average lead time":m.average_lead_time_days==null?"Insufficient history":m.average_lead_time_days.toFixed(1)+" days","Median lead time":m.median_lead_time_days==null?"Insufficient history":m.median_lead_time_days+" days","Ordered value":money(m.ordered_value)}).map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl></>:<State error={q.isError}/>}</section>
}
function Dependencies({id}:{id:string}){
  const q=useData<{component_dependencies:Row[]}>("suppliers/"+encodeURIComponent(id)+"/dependencies");
  return <section><h2>Component exposure</h2><small>SQL bill of materials · component usage per assembly</small>{q.data?.component_dependencies ? <Grid rows={q.data.component_dependencies} labels={{parent_sku:"Assembly",component_sku:"Component",quantity_per_unit:"Units per assembly"}}/>:<State error={q.isError}/>}</section>
}
export function ControlTower(){
  const q=useData<{items:Risk[];freshness:string;projection_version:number|null}>("risks");
  const suppliers=useData<Page>("suppliers?page_size=100");
  const [selected,setSelected]=useState("");
  const id=selected || String(suppliers.data?.items[0]?.supplier_id ?? "");
  return <><Dashboard/><section><h2>Inventory risk</h2>{q.data ? <><small>{q.data.freshness} · Persisted risk scores, 30-day horizon</small>{q.data.items.length ? <><dl className="metrics">{["CRITICAL","HIGH","MEDIUM","LOW"].map(s=><div key={s}><dt>{s}</dt><dd>{q.data.items.filter(r=>r.severity===s).length}</dd></div>)}</dl><p>{q.data.items.filter(r=>r.first_shortage_date).length} SKU and warehouse pairs have a projected shortage.</p></>:<p>No evaluated risk records.</p>}<Link to="/risk">Inspect risk explanations</Link></>:<State error={q.isError}/>}</section><section><label>Performance by supplier<select value={id} onChange={e=>setSelected(e.target.value)}>{suppliers.data?.items.map(r=><option key={String(r.supplier_id)} value={String(r.supplier_id)}>{r.supplier_id} · {r.name}</option>)}</select></label></section>{id && <SupplierPerformance id={id}/>}<Overview/></>
}
export function ProcurementWorkspace(){
  const [params]=useSearchParams();
  const tabs=["orders","shipments","invoices"] as const;
  const tab=params.get("tab") ?? "orders";
  return <><nav className="filters" aria-label="Procurement sections">{tabs.map(t=>{const next=new URLSearchParams(params);next.set("tab",t);next.delete("q");return <Link key={t} aria-current={t===tab?"page":undefined} to={"?"+next}>{t==="orders"?"Purchase orders":t==="shipments"?"Shipments":"Invoice reconciliation"}</Link>})}</nav>{params.get("supplier_id") && <p>Supplier {params.get("supplier_id")} · <Link to="/procurement">Clear filter</Link></p>}{tab==="invoices"?<InvoiceWorkspace/>:<Records key={tab+params.toString()} resource={tab==="shipments"?"shipments":"purchase-orders"} title={tab==="shipments"?"Shipments":"Purchase orders"}/>}</>
}

export function RiskMonitor() {
  const query = useData<{ items: Risk[] }>("risks");
  if (!query.data) return <State error={query.isError} />;
  return (
    <section>
      <h2>Risk alerts</h2>
      <Grid rows={query.data.items} labels={{ sku_id: "SKU", warehouse_id: "Warehouse", score: "Score", severity: "Severity", first_shortage_date: "First shortage" }} />
      <ScenarioSimulator />
    </section>
  );
}

type Invoice = Row & { invoice_id: string; invoice_number: string; classification: string; supplier_name: string };
function InvoiceEvidence({invoice}:{invoice:Pick<Invoice,"invoice_id"|"invoice_number">}) {
  const query = useData<{reasons:string[]; evidence:Row[]}>("invoices/" + encodeURIComponent(invoice.invoice_id) + "/matching");
  if (!query.data) return <State error={query.isError} />;
  return <section aria-label="Invoice matching evidence">
    <h3>{invoice.invoice_number} · Matching evidence</h3>
    <p>{query.data.reasons?.join(" ") || "No matching discrepancy detected."}</p>
    <Grid rows={query.data.evidence ?? []} labels={{po_id:"Purchase order",po_line_id:"Order line",ordered_qty:"Ordered",received_qty:"Received",invoiced_qty:"Invoiced",price_delta:"Unit price difference",receipts:"Receipt references"}} />
    <small>Tax assessment requires a contract tax basis; no tax conclusion is inferred here.</small>
  </section>;
}
export function InvoiceWorkspace() {
  const [params] = useSearchParams();
  const linkedInvoice = params.get("invoice_id");
  const [status, setStatus] = useState("");
  const [page,setPage]=useState(1);
  const [selected,setSelected]=useState<Invoice|null>(null);
  const query = useData<{ items: Invoice[]; total: number }>("invoice-workspace?page="+page+"&page_size=15" + (status ? "&status=" + status : ""));
  return <section aria-label="Invoice discrepancy workspace">
    <h2>Invoice reconciliation</h2>
    {linkedInvoice && <InvoiceEvidence invoice={{invoice_id:linkedInvoice, invoice_number:linkedInvoice}} />}
    <label>Matching status <select value={status} onChange={e=>{setStatus(e.target.value);setPage(1);setSelected(null)}}><option value="">All</option>{["MATCHED","PENDING_RECEIPT","QUANTITY_MISMATCH","PRICE_MISMATCH","DUPLICATE_INVOICE","REVIEW_REQUIRED"].map(s=><option key={s}>{s}</option>)}</select></label>
    {query.data ? <>{query.data.items.length ? <div className="table-wrap"><table><thead><tr>{["Invoice","Supplier","Amount incl. tax","Matching status"].map(h=><th key={h} scope="col">{h}</th>)}</tr></thead><tbody>{query.data.items.map(i=><tr key={i.invoice_id}><td><button onClick={()=>setSelected(i)}>{i.invoice_number}</button></td><td>{i.supplier_name}</td><td>{i.invoice_amount==null?"Unavailable":new Intl.NumberFormat("en-IN",{style:"currency",currency:String(i.currency)}).format(Number(i.invoice_amount))}</td><td>{i.classification}</td></tr>)}</tbody></table></div>:<p>No matching records.</p>}<div className="pager"><button disabled={page===1} onClick={()=>{setPage(page-1);setSelected(null)}}>Previous</button><span>Page {page} · {query.data.total} invoices</span><button disabled={page*15>=query.data.total} onClick={()=>{setPage(page+1);setSelected(null)}}>Next</button></div></>:<><State error={query.isError}/>{query.isError && <button onClick={()=>query.refetch()}>Retry invoices</button>}</>}
    {selected && <InvoiceEvidence invoice={selected}/>}
  </section>;
}

export function ScenarioSimulator() {
  const [delay, setDelay] = useState(5);
  const [result, setResult] = useState<{ result?: { baseline: Row[]; delayed: Row[]; mitigated: Row[] }; canonical_state_changed?: boolean } | null>(null);
  const run = async () => { const response = await fetch("/api/v1/simulate", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ scenario_type: "SIGNATURE", delay_days: delay }) }); if (response.ok) setResult(await response.json()); };
  return <section aria-label="Scenario simulator"><h2>Scenario simulator</h2><div className="filters"><label>Delay days <input aria-label="Delay days" type="number" min="1" value={delay} onChange={e => setDelay(Number(e.target.value))} /></label><button onClick={run}>Run signature scenario</button></div>{result?.result && <><p>Hypothetical only · canonical state changed: {String(result.canonical_state_changed)}</p><Grid rows={result.result.baseline.map((row, i) => ({ day: i, baseline: row.ending_inventory, delayed: result.result!.delayed[i].ending_inventory, mitigated: result.result!.mitigated[i].ending_inventory }))} labels={{ day: "Day", baseline: "Baseline", delayed: "Delayed", mitigated: "Mitigated" }} /></>}</section>;
}
function State({ error }: { error: boolean }) {
  return (
    <p role="status">
      {error
        ? "Unable to load records. Check the API connection."
        : "Loading records…"}
    </p>
  );
}
function Grid({
  rows,
  labels,
  links = false,
}: {
  rows: Row[];
  labels: Record<string, string>;
  links?: boolean;
}) {
  if (!rows.length) return <p>No matching records.</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {Object.entries(labels).map(([key, label]) => (
              <th key={key} scope="col">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={Object.keys(labels)
                .map((k) => row[k])
                .join("|")}
            >
              {Object.keys(labels).map((key) => (
                <td key={key}>
                  {links && key === "supplier_id" ? (
                    <Link to={"/suppliers/" + row[key]}>{row[key]}</Link>
                  ) : (
                    row[key]
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export function Records({
  resource,
  title,
}: {
  resource: keyof typeof columns;
  title: string;
}) {
  const [route] = useSearchParams();
  const [status,setStatus] = useState("");
  const [sort,setSort] = useState("");
  const [page, setPage] = useState(1),
    [search, setSearch] = useState(route.get("q") ?? ""),
    [warehouse, setWarehouse] = useState("");
  const params = new URLSearchParams({
    page: String(page),
    page_size: "15",
    q: search,
    warehouse_id: warehouse,
    status, sort,
    supplier_id: resource === "shipments" || resource === "purchase-orders" ? route.get("supplier_id") ?? "" : "",
  });
  const query = useData<Page>(resource + "?" + params);
  return (
    <section>
      <h2>{title}</h2>
      <div className="filters">
        {resource === "suppliers" && <><label>Supplier status<select value={status} onChange={e=>{setStatus(e.target.value);setPage(1)}}><option value="">All statuses</option><option>ACTIVE</option><option>INACTIVE</option></select></label><label>Sort suppliers<select value={sort} onChange={e=>{setSort(e.target.value);setPage(1)}}><option value="">Supplier ID</option><option value="name">Name A–Z</option><option value="-approved_products">Most approved products</option></select></label></>}
        <label>
          {resource === "inventory"
            ? "Product or SKU"
            : "Search " + title.toLowerCase()}
          <input
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
          />
        </label>
        {resource === "inventory" && (
          <WarehouseFilter
            value={warehouse}
            change={(v) => {
              setWarehouse(v);
              setPage(1);
            }}
          />
        )}
      </div>
      {query.data ? (
        <>
          <Grid
            rows={query.data.items}
            labels={columns[resource]}
            links={resource === "suppliers"}
          />
          <div className="pager">
            <button disabled={page === 1} onClick={() => setPage(page - 1)}>
              Previous
            </button>
            <span>
              Page {page} of {Math.max(1, Math.ceil(query.data.total / 15))} ·{" "}
              {query.data.total} records
            </span>
            <button
              disabled={page * 15 >= query.data.total}
              onClick={() => setPage(page + 1)}
            >
              Next
            </button>
          </div>
        </>
      ) : (
        <><State error={query.isError} />{query.isError && <button onClick={()=>query.refetch()}>Retry records</button>}</>
      )}
    </section>
  );
}
function WarehouseFilter({
  value,
  change,
}: {
  value: string;
  change: (v: string) => void;
}) {
  const query = useData<Page>("warehouses");
  return (
    <label>
      Warehouse
      <select aria-label="Warehouse" value={value} onChange={(e) => change(e.target.value)}>
        <option value="">All warehouses</option>
        {query.data?.items.map((w) => (
          <option key={String(w.warehouse_id)} value={String(w.warehouse_id)}>
            {w.name}
          </option>
        ))}
      </select>
    </label>
  );
}
export function SupplierDetail() {
  const { id } = useParams();
  const query = useData<{
    name: string;
    region: string;
    status: string;
    products: Row[];
  }>("suppliers/" + encodeURIComponent(id ?? ""));
  return (
    <>
      <Link to="/suppliers">← Suppliers</Link>
      {query.data ? (
        <>
          <h1>{query.data.name}</h1>
          <p>
            {id} · {query.data.region} · {query.data.status}
          </p>
          <Link to={"/procurement?supplier_id="+encodeURIComponent(id ?? "")}>View related purchase orders</Link>
          <SupplierPerformance id={id ?? ""} />
          <Dependencies id={id ?? ""} />
          <section>
            <h2>Approved products</h2>
            <Grid
              rows={query.data.products}
              labels={{
                sku_id: "SKU",
                name: "Product",
                unit_cost: "Unit cost (INR)",
                lead_time_days: "Lead time (days)",
              }}
            />
          </section>
        </>
      ) : (
        <State error={query.isError} />
      )}
    </>
  );
}
