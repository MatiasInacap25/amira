import { WaybillVerification } from "@/components/marketplace/waybill-verification";

export default async function VerifyWaybillPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return <WaybillVerification token={token} />;
}
