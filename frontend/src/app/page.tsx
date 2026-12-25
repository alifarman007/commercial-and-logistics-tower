import { ComingSoon } from "@/components/ui/coming-soon";
import { LiveStamp } from "@/features/home/live-stamp";
import { PortDrawing } from "@/features/home/port-drawing";

export default function HomePage() {
  return (
    <ComingSoon
      title="Home"
      lead="The starting point for the commercial and logistics team."
      meta={<LiveStamp />}
      points={[
        { name: "Overview", detail: "Every bot at a glance, and what needs a person." },
        { name: "Smart search", detail: "Find an order, shipment or document in plain words." },
      ]}
      picture={<PortDrawing />}
    />
  );
}
