import { Brand } from "./brand";
import { ProfileMenu } from "./profile-menu";

/** Logo and profile on phones and tablets. From 1040px wide the sidebar has both. */
export function TopBar() {
  return (
    <div className="sticky top-0 z-20 flex h-15 items-center justify-between border-b border-rule bg-nav px-4 max-[359px]:px-2.5 desk:hidden">
      <Brand />
      <ProfileMenu place="bar" />
    </div>
  );
}
