import { PrintableServiceWaybill } from "@/components/marketplace/service-waybill";

export default async function WaybillPage({ params, searchParams }: {
  params: Promise<{ serviceId: string }>;
  searchParams: Promise<{ as?: string | string[] }>;
}) {
  const { serviceId } = await params;
  const { as } = await searchParams;
  const side = as === "admin" || as === "provider" ? as : "customer";
  return <PrintableServiceWaybill serviceId={serviceId} side={side} />;
}
