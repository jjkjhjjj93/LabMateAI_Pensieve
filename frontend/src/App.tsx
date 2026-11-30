import { lazy, Suspense } from "react";
import { useTranslation } from "react-i18next";
import { Route, Routes } from "react-router-dom";
import Sidebar from "./components/Sidebar";
import { Empty, Skeleton } from "./components/ui";
import { useApi } from "./hooks";
import Extraction from "./pages/Extraction";
import Home from "./pages/Home";
import Interests from "./pages/Interests";
import Notes from "./pages/Notes";
import Papers from "./pages/Papers";
import Safety from "./pages/Safety";
import Settings from "./pages/Settings";
import Tasks from "./pages/Tasks";

// 물질·반응 화면은 처음 열 때 불러온다(초기 번들 크기 축소)
const Materials = lazy(() => import("./pages/Materials"));
const Reaction = lazy(() => import("./pages/Reaction"));
const Calendar = lazy(() => import("./pages/Calendar"));
const PaperSearch = lazy(() => import("./pages/PaperSearch"));
const OptimizeList = lazy(() => import("./pages/optimize/OptimizeList"));
const OptimizeNew = lazy(() => import("./pages/optimize/OptimizeNew"));
const OptimizeCampaign = lazy(() => import("./pages/optimize/OptimizeCampaign"));

export default function App() {
  const { t } = useTranslation();
  const health = useApi<{ status: string; demo?: boolean }>("/health");
  return (
    <div className="app">
      <a className="skip-link" href="#main">{t("본문으로 건너뛰기")}</a>
      <Sidebar />
      <main className="main" id="main" tabIndex={-1}>
        {health.data?.demo && (
          <div className="notice warn" role="status" style={{ marginBottom: 16 }}>
            <strong>{t("데모 데이터로 실행 중입니다.")}</strong> {t("여기서 만든 노트·파일은 데모 전용 폴더(backend/data_demo)에 저장되어 실제 연구 데이터와 섞이지 않습니다. 실제 데이터로 쓰려면 이 창을 닫고 start.bat(또는 ./start.sh)으로 실행하세요.")}
          </div>
        )}
        <Suspense fallback={<Skeleton lines={6} />}>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/interests" element={<Interests />} />
          <Route path="/papers" element={<Papers />} />
          <Route path="/papers/search" element={<PaperSearch />} />
          <Route path="/papers/extraction" element={<Extraction />} />
          <Route path="/tasks" element={<Tasks />} />
          <Route path="/tasks/calendar" element={<Calendar />} />
          <Route path="/notes" element={<Notes />} />
          <Route path="/optimize" element={<OptimizeList />} />
          <Route path="/optimize/new" element={<OptimizeNew />} />
          <Route path="/optimize/:id" element={<OptimizeCampaign />} />
          <Route path="/materials" element={<Materials />} />
          <Route path="/materials/reaction" element={<Reaction />} />
          <Route path="/safety" element={<Safety view="msds" />} />
          <Route path="/safety/laws" element={<Safety view="laws" />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="*" element={<Empty title={t("페이지를 찾을 수 없습니다")} />} />
        </Routes>
        </Suspense>
      </main>
    </div>
  );
}
