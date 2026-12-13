import { Route, Routes } from "react-router-dom";
import { AccountPage } from "./AccountPage";
import { Home } from "./Home";

export function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/accounts/:id" element={<AccountPage />} />
    </Routes>
  );
}
