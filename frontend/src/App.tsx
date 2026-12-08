import { NavLink, Route, Routes } from "react-router-dom";
import { SystemStatus } from "./components/SystemStatus";

const modules = [
  ["Overview", "/", "Operational reporting"],
  ["Suppliers", "/suppliers", "Supplier performance monitoring"],
  ["Procurement", "/procurement", "Purchase orders and invoice reconciliation"],
  ["Inventory", "/inventory", "Warehouse inventory projections"],
  ["Risk Monitor", "/risk", "Supplier disruption analysis"],
  ["Documents", "/documents", "Procurement document search"],
  ["AI Copilot", "/copilot", "Evidence-grounded questions and answers"],
  ["Evaluation Lab", "/evaluation", "Retrieval and answer evaluation"],
];

export default function App() {
  return (
    <div className="layout">
      <aside>
        <strong className="brand">SupplyLens AI</strong>
        <nav aria-label="Workspace">
          {modules.map(([name, path]) => (
            <NavLink key={path} end to={path}>
              {name}
            </NavLink>
          ))}
        </nav>
      </aside>
      <main>
        <header>Arbor Furniture Distribution Pvt. Ltd.</header>
        <Routes>
          {modules.map(([name, path, feature]) => (
            <Route
              key={path}
              path={path}
              element={
                <>
                  <h1>{name}</h1>
                  <section>
                    <small>Planned module</small>
                    <h2>{feature}</h2>
                    <p>This workspace is a Phase 0 placeholder.</p>
                  </section>
                  {path === "/" && <SystemStatus />}
                </>
              }
            />
          ))}
          <Route path="*" element={<h1>Page not found</h1>} />
        </Routes>
      </main>
    </div>
  );
}
