import { Button } from "@/components/ui/button";

export function HomePage() {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Sweeps</h1>
        <p className="text-sm text-muted-foreground">
          Sutra catalogue — placeholder home page.
        </p>
      </div>
      <Button>New sweep</Button>
    </div>
  );
}
