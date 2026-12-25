import Link from "next/link";
import { PageHeader } from "@/components/ui/page-header";

export default function NotFound() {
  return (
    <div className="page-x pt-7 desk:pt-9">
      <PageHeader title="Page not found">This page does not exist or has moved.</PageHeader>
      <Link href="/" className="text-cyan underline underline-offset-4">
        Go to Home
      </Link>
    </div>
  );
}
