import { useEffect, useState } from "react";
import { fetchAccount, type Account } from "./api";
import { formatMoney } from "./format";

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "loaded"; account: Account };

export function AccountPage({ accountId }: { accountId: number }) {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    let live = true;
    fetchAccount(accountId).then(
      (account) => live && setState({ kind: "loaded", account }),
      () => live && setState({ kind: "error", message: "We could not load this account." }),
    );
    return () => {
      live = false;
    };
  }, [accountId]);

  if (state.kind === "loading") return <p role="status">Loading account…</p>;
  if (state.kind === "error") return <p role="alert">{state.message}</p>;
  const { account } = state;
  return (
    <section aria-labelledby="account-heading">
      <h1 id="account-heading">{account.owner}</h1>
      <dl>
        <dt>Balance</dt>
        <dd className="balance">{formatMoney(account.balance, account.currency)}</dd>
      </dl>
    </section>
  );
}
