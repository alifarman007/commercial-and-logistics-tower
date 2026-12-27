import { Brand } from "./brand";
import { ProfileMenu } from "./profile-menu";

/** Floating logo and profile on phones and tablets. From 1040px wide the sidebar has both. */
export function TopBar() {
  return (
    <div className="sticky top-0 z-20 h-15 px-2 pt-1.5 desk:hidden">
      <div className="on-nav flex h-13.5 items-center justify-between rounded-xl bg-nav pr-2 pl-3.5 shadow-[0_12px_30px_-14px_var(--color-shade)] inset-ring inset-ring-rule max-[359px]:pl-2.5">
        <Brand />
        <ProfileMenu place="bar" />
      </div>
    </div>
  );
}
