import { Link } from "react-router-dom";
import { Header } from "./Header";

export function Home() {
  return (
    <main>
      <Header />
      <Link to="/accounts/1">Your account</Link>
    </main>
  );
}
