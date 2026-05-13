import { QueryClient } from "@tanstack/react-query";
import {
  createRootRouteWithContext,
  createRoute,
  Outlet,
} from "@tanstack/react-router";

import { AppShell } from "@/components/AppShell";
import { HomePage } from "@/routes/HomePage";
import { SweepDetailPage } from "@/routes/SweepDetailPage";
import { RunDetailPage } from "@/routes/RunDetailPage";
import { PlotsIndexPage } from "@/routes/PlotsIndexPage";

interface RouterContext {
  queryClient: QueryClient;
}

const rootRoute = createRootRouteWithContext<RouterContext>()({
  component: () => (
    <AppShell>
      <Outlet />
    </AppShell>
  ),
});

const homeRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: HomePage,
});

const sweepDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/sweeps/$sweepId",
  component: SweepDetailPage,
});

const runDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs/$runId",
  component: RunDetailPage,
});

const plotsIndexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/plots",
  component: PlotsIndexPage,
});

export const routeTree = rootRoute.addChildren([
  homeRoute,
  sweepDetailRoute,
  runDetailRoute,
  plotsIndexRoute,
]);
