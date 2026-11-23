import { useTranslation } from "react-i18next";
import { useApi } from "../hooks";

/** 열역학 라이브러리 설치 여부. 없으면 안내만 보여주고 다른 기능에는 영향이 없다. */
export function useThermoStatus() {
  return useApi<{ available: boolean; coolprop: boolean; coolprop_fluids?: number; message?: string;
    cantera?: { available: boolean; version?: string; species_count?: number; message?: string } }>("/materials/status");
}

export function ThermoMissing({ message }: { message?: string }) {
  const { t } = useTranslation();
  return (
    <div className="notice warn" role="alert">
      {message || t("열역학 라이브러리가 설치되지 않았습니다.")}
      <pre className="code" style={{ marginTop: 8 }}>cd backend{"\n"}pip install -r requirements.txt</pre>
    </div>
  );
}
