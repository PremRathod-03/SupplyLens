import { Link, useParams, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

type Entity = { entity_type: string; entity_id: string };
type DocumentRecord = {
  document_id: string; logical_id: string; title: string; document_type: string;
  supplier_id: string | null; version: number; page_count: number; file_size: number;
  checksum: string; processing_status: string; source_classification: string;
  access_scope: string; effective_date: string | null; expiry_date: string | null;
  is_current: boolean; entities: Entity[]; extraction_coverage?: number | null;
  parent_count?: number | null; child_count?: number | null;
  processing_warnings?: string[] | null; processed_at?: string | null;
};
type DocumentPage = { items: DocumentRecord[]; total: number };
const pageSize = 15;
const documentTypes: Record<string, string> = {
  CONTRACT: "Supplier contract", PURCHASE_ORDER: "Purchase order", INVOICE: "Supplier invoice",
};

function useDocuments<T>(path: string) {
  return useQuery({
    queryKey: ["document-library", path],
    queryFn: async ({ signal }): Promise<T> => {
      const response = await fetch("/api/v1/documents" + path, { signal });
      if (!response.ok) throw new Error("Document request failed");
      return response.json();
    },
  });
}

function statusLabel(status: string) {
  if (status === "READY_FOR_EXTRACTION") return "Stored · awaiting extraction";
  if (status === "CHUNKED") return "Chunked · ready for future indexing";
  return status;
}

function Failure({ retry }: { retry: () => void }) {
  return <div role="alert">Document data is unavailable. <button onClick={retry}>Retry</button></div>;
}

function EntityReference({ entity }: { entity: Entity }) {
  const id = encodeURIComponent(entity.entity_id);
  const type = entity.entity_type.toLowerCase();
  const paths: Record<string, string> = {
    supplier: "/suppliers/" + id,
    purchase_order: "/procurement?tab=orders&q=" + id,
    invoice: "/procurement?tab=invoices&invoice_id=" + id,
    shipment: "/procurement?tab=shipments&q=" + id,
  };
  return paths[type] ? <Link to={paths[type]}>{entity.entity_id}</Link> : <>{entity.entity_id}</>;
}

export function DocumentLibrary() {
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number.parseInt(params.get("page") || "1", 10) || 1);
  const request = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  for (const key of ["q", "supplier_id", "document_type", "status"]) {
    const value = params.get(key);
    if (value) request.set(key, value);
  }
  const query = useDocuments<DocumentPage>("?" + request);
  function update(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (key !== "page") next.delete("page");
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }
  return <section aria-label="Document library">
    <h2>Document library</h2>
    <div className="filters">
      <label>Search metadata<input value={params.get("q") || ""} onChange={e => update("q", e.target.value)} /></label>
      <label>Document type<select value={params.get("document_type") || ""} onChange={e => update("document_type", e.target.value)}>
        <option value="">All types</option>{Object.entries(documentTypes).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </select></label>
      <label>Supplier ID<input value={params.get("supplier_id") || ""} onChange={e => update("supplier_id", e.target.value)} /></label>
      <label>Processing status<select value={params.get("status") || ""} onChange={e => update("status", e.target.value)}>
        <option value="">All statuses</option>{["STORED", "READY_FOR_EXTRACTION"].map(s => <option key={s} value={s}>{statusLabel(s)}</option>)}
      </select></label>
    </div>
    {query.isPending && <p role="status">Loading documents…</p>}
    {query.isError && <Failure retry={() => query.refetch()} />}
    {query.data && <>
      <p aria-live="polite">{query.data.total} {query.data.total === 1 ? "document" : "documents"}</p>
      {query.data.items.length ? <div className="table-wrap"><table>
        <thead><tr>{["Title", "Type", "Supplier", "Version", "Pages", "Bytes", "Source", "Processing"].map(h => <th scope="col" key={h}>{h}</th>)}</tr></thead>
        <tbody>{query.data.items.map(doc => <tr key={doc.document_id}>
          <td><Link to={"/documents/" + encodeURIComponent(doc.document_id)}>{doc.title}</Link></td>
          <td>{documentTypes[doc.document_type] || doc.document_type}</td><td>{doc.supplier_id || "—"}</td>
          <td>{doc.version}</td><td>{doc.page_count}</td><td>{doc.file_size.toLocaleString()}</td>
          <td>{doc.source_classification}</td><td>{statusLabel(doc.processing_status)}</td>
        </tr>)}</tbody></table></div> : <p>No documents match these filters.</p>}
      <div className="pager"><button disabled={page <= 1} onClick={() => update("page", String(page - 1))}>Previous</button>
        <span>Page {page}</span><button disabled={page * pageSize >= query.data.total} onClick={() => update("page", String(page + 1))}>Next</button></div>
    </>}
    <small>Document ingestion requires local administrator access.</small>
  </section>;
}

export function DocumentDetail() {
  const { id } = useParams();
  const path = "/" + encodeURIComponent(id || "");
  const details = useDocuments<DocumentRecord>(path);
  const versions = useDocuments<{ items: DocumentRecord[] }>(path + "/versions");
  const doc = details.data;
  return <>
    <Link to="/documents">← Document library</Link>
    {details.isPending && <p role="status">Loading document…</p>}
    {details.isError && <Failure retry={() => details.refetch()} />}
    {doc && <><h1>{doc.title}</h1><section><h2>Document metadata</h2>
      <dl className="document-fields">{Object.entries({
        Type: documentTypes[doc.document_type] || doc.document_type, Source: doc.source_classification,
        "Access scope": doc.access_scope, Processing: statusLabel(doc.processing_status),
        "Extraction coverage": doc.extraction_coverage == null ? "Not processed" : Math.round(doc.extraction_coverage * 100) + "%",
        "Parent chunks": doc.parent_count ?? "Not processed", "Child chunks": doc.child_count ?? "Not processed", Version: doc.version,
        "Effective date": doc.effective_date, "Expiry date": doc.expiry_date, Pages: doc.page_count,
        Bytes: doc.file_size, "Logical ID": doc.logical_id,
      }).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value ?? "—"}</dd></div>)}</dl>
      <p>SHA-256 <code style={{ overflowWrap: "anywhere" }}>{doc.checksum}</code></p>
      <a href={"/api/v1/documents" + path + "/content"} target="_blank" rel="noopener noreferrer">Open PDF</a>
    </section><section><h2>Extracted content</h2><ExtractionPanel id={doc.document_id} />
    </section><section><h2>Chunks</h2><ChunkPanel id={doc.document_id} />
    </section><section><h2>Related business records</h2>
      {doc.entities.length ? <ul>{doc.entities.map(entity => <li key={entity.entity_type + entity.entity_id}>{entity.entity_type} · <EntityReference entity={entity} /></li>)}</ul> : <p>No linked records.</p>}
    </section><section><h2>Version history</h2>
      {versions.isPending && <p role="status">Loading versions…</p>}
      {versions.isError && <Failure retry={() => versions.refetch()} />}
      {versions.data && <ul>{versions.data.items.map(v => <li key={v.document_id}><Link to={"/documents/" + encodeURIComponent(v.document_id)}>Version {v.version}</Link>{v.is_current && " · current"}</li>)}</ul>}
    </section></>}
  </>;
}

function ExtractionPanel({id}:{id:string}) {
  const query = useDocuments<{pages: Array<{page_number:number;normalized_text:string;status:string;warnings:string[]}>;tables:Array<{table_id:string;page_number:number;headers:string[];rows:string[][]}>}>("/"+encodeURIComponent(id)+"/extraction");
  if (query.isPending) return <p role="status">Loading extracted pages…</p>;
  if (query.isError) return <Failure retry={() => query.refetch()} />;
  const pages = query.data?.pages ?? [];
  const tables = query.data?.tables ?? [];
  if (!pages.length) return <p>Extraction has not completed.</p>;
  return <><p>{pages.length} extracted pages</p>{pages.map(page => <article key={page.page_number}><h3>Page {page.page_number} · {page.status}</h3><pre className="document-text">{page.normalized_text || "No native text. OCR required."}</pre>{page.warnings?.map(w => <small key={w}>Warning: {w}</small>)}</article>)}{tables.length > 0 && <><h3>Detected tables</h3>{tables.map(table => <div className="table-wrap" key={table.table_id}><p>Table {table.table_id} · page {table.page_number}</p><table><thead><tr>{table.headers.map(h => <th scope="col" key={h}>{h}</th>)}</tr></thead><tbody>{table.rows.map((row,i)=><tr key={i}>{row.map((value,j)=><td key={j}>{value}</td>)}</tr>)}</tbody></table></div>)}</>}</>;
}

function ChunkPanel({id}:{id:string}) {
  const query = useDocuments<{items:Array<{chunk_id:string;chunk_type:string;parent_chunk_id:string|null;section_title:string;clause_id:string|null;text:string;token_count:number;page_start:number;page_end:number}>;total:number}>("/"+encodeURIComponent(id)+"/chunks?page_size=100");
  if (query.isPending) return <p role="status">Loading chunks…</p>;
  if (query.isError) return <Failure retry={() => query.refetch()} />;
  const items = query.data?.items ?? [];
  if (!items.length) return <p>No chunks yet.</p>;
  return <><p>{query.data?.total ?? items.length} chunks · token counts are provisional estimates</p><div className="table-wrap"><table><thead><tr>{["Type","Section","Clause","Tokens","Pages","Parent","Text"].map(h=><th scope="col" key={h}>{h}</th>)}</tr></thead><tbody>{items.map((chunk, index)=><tr key={chunk.chunk_id || "chunk-" + index}><td>{chunk.chunk_type}</td><td>{chunk.section_title}</td><td>{chunk.clause_id || "—"}</td><td>{chunk.token_count}</td><td>{chunk.page_start}–{chunk.page_end}</td><td>{chunk.parent_chunk_id || "—"}</td><td>{chunk.text}</td></tr>)}</tbody></table></div></>;
}
