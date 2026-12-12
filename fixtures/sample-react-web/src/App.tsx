import { AccountPage } from "./AccountPage";

/** One page: the account named by `?account=<id>` (default 1). */
export function App() {
  const id = Number(new URLSearchParams(window.location.search).get("account") ?? "1");
  return (
    <main>
      <AccountPage accountId={id} />
    </main>
  );
}
