import { useEffect, useState } from "react";
import { fetchAccount } from "./api";
import { Header } from "./Header";

export function AccountPage() {
  const [owner, setOwner] = useState("");
  useEffect(() => {
    fetchAccount(1).then((a) => setOwner(a.owner));
  }, []);
  return (
    <section>
      <Header />
      <p>{owner}</p>
    </section>
  );
}
