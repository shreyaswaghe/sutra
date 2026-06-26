import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createRouter } from "@tanstack/react-router";

import { routeTree } from "@/router";
import { subscribeBroadcasts } from "@/lib/broadcast";
import { RouteError } from "@/components/RouteError";
import "@/index.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
    },
  },
});

// Cross-tab cache invalidation. Every other Sutra tab listening on the same
// BroadcastChannel will refetch matching keys when this tab mutates state.
subscribeBroadcasts(queryClient);

const router = createRouter({
  routeTree,
  context: { queryClient },
  defaultPreload: "intent",
  // Loader / render failures get our own UI instead of the "Something
  // went wrong / Hide Error" default. Surfaces a "back to sweeps" exit
  // so users never get marooned on a 404.
  defaultErrorComponent: RouteError,
  defaultNotFoundComponent: () => (
    <RouteError error={new Error("Not found")} />
  ),
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>
);
