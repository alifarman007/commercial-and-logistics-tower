import Link from "next/link";
import { PageTitle } from "@/components/ui/page-title";

export default function NotFound() {
  return (
    <div className="flex flex-col items-start gap-5 page-x pt-7 desk:pt-11">
      <PageTitle text="Nothing here" size="soon" />
      <p className="text-body text-soft desk:text-lead">This page does not exist or has moved.</p>
      <Link href="/" className="font-semibold text-cyan underline underline-offset-4">
        Go to Home
      </Link>
    </div>
  );
}
