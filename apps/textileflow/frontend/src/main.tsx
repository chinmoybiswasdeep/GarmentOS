import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { Shell } from "@/components/shell";
import { NotFound } from "@/components/ui";
import { queryClient } from "@/lib/api";
import { AiRun, AiRuns } from "@/pages/ai-runs";
import Approvals from "@/pages/approvals";
import Audit from "@/pages/audit";
import Catalogue from "@/pages/catalogue";
import Document from "@/pages/document";
import Documents from "@/pages/documents";
import Finance from "@/pages/finance";
import Handbook from "@/pages/handbook";
import Inventory from "@/pages/inventory";
import Login from "@/pages/login";
import Order from "@/pages/order";
import OrderNew from "@/pages/order-new";
import Orders from "@/pages/orders";
import Overview from "@/pages/overview";
import { Inspection, Quality, QualityModel } from "@/pages/quality";
import { Floor, FloorBatch, Simulation, SimulationRun } from "@/pages/floor";
import Suppliers from "@/pages/suppliers";
import "./styles.css";

const router = createBrowserRouter([
  {
    path: "/",
    Component: Shell,
    children: [
      { index: true, Component: Overview },
      { path: "login", Component: Login },
      { path: "orders", Component: Orders },
      { path: "orders/new", Component: OrderNew },
      { path: "orders/:id", Component: Order },
      { path: "documents", Component: Documents },
      { path: "documents/:id", Component: Document },
      { path: "approvals", Component: Approvals },
      { path: "inventory", Component: Inventory },
      { path: "suppliers", Component: Suppliers },
      { path: "catalogue", Component: Catalogue },
      { path: "finance", Component: Finance },
      { path: "quality", Component: Quality },
      { path: "quality/model", Component: QualityModel },
      { path: "quality/:id", Component: Inspection },
      { path: "floor", Component: Floor },
      { path: "floor/batches/:code", Component: FloorBatch },
      { path: "floor/simulation", Component: Simulation },
      { path: "floor/simulation/:id", Component: SimulationRun },
      { path: "handbook", Component: Handbook },
      { path: "ai", Component: AiRuns },
      { path: "ai/:id", Component: AiRun },
      { path: "audit", Component: Audit },
      { path: "*", Component: NotFound },
    ],
  },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
