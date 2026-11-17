import { useTranslation } from "react-i18next";
import { Route, Routes } from "react-router-dom";
import Sidebar from "./components/Sidebar";
import { Empty } from "./components/ui";
import Extraction from "./pages/Extraction";
import Home from "./pages/Home";
import Interests from "./pages/Interests";
import Notes from "./pages/Notes";
import Papers from "./pages/Papers";
import Safety from "./pages/Safety";
import Settings from "./pages/Settings";
import Tasks from "./pages/Tasks";

export default function App() {
  const { t } = useTranslation();
  return (
    <div className="app">
      <a className="skip-link" href="#main">{t("본문으로 건너뛰기")}</a>
      <Sidebar />
      <main className="main" id="main" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/interests" element={<Interests />} />
          <Route path="/papers" element={<Papers />} />
          <Route path="/papers/extraction" element={<Extraction />} />
          <Route path="/tasks" element={<Tasks />} />
          <Route path="/notes" element={<Notes />} />
          <Route path="/safety" element={<Safety view="msds" />} />
          <Route path="/safety/laws" element={<Safety view="laws" />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="*" element={<Empty title={t("페이지를 찾을 수 없습니다")} />} />
        </Routes>
      </main>
    </div>
  );
}
