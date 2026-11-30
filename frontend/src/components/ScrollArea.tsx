import { ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

/** 페이지 스크롤과 따로 움직이는 스크롤 영역.
 *  - 안에서 끝까지 스크롤해도 바깥(전체 화면)으로 스크롤이 넘어가지 않는다(overscroll-behavior: contain).
 *  - 위·아래에 더 볼 내용이 있으면 가장자리에 흐림 효과와 안내를 보여 따로 움직이는 영역임을 알린다.
 *  - 키보드로도 스크롤할 수 있도록 포커스를 받는다. */
export default function ScrollArea({ label, className = "", children, deps = [] }: {
  label: string; className?: string; children: ReactNode; deps?: unknown[];
}) {
  const { t } = useTranslation();
  const ref = useRef<HTMLDivElement>(null);
  const [edge, setEdge] = useState({ top: false, bottom: false });
  const update = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    setEdge({ top: el.scrollTop > 4, bottom: el.scrollTop + el.clientHeight < el.scrollHeight - 4 });
  }, []);
  useEffect(() => {
    update();
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(update);
    ro.observe(el);
    Array.from(el.children).forEach((c) => ro.observe(c));
    return () => ro.disconnect();
  }, [update, ...deps]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className={"scroll-area" + (edge.top ? " at-top-more" : "") + (edge.bottom ? " at-bottom-more" : "")}>
      <div ref={ref} className={"scroll-area-body " + className} tabIndex={0} role="region" aria-label={label} onScroll={update}>
        {children}
      </div>
      {edge.top && (
        <button type="button" className="scroll-area-top" onClick={() => ref.current?.scrollTo({ top: 0, behavior: "smooth" })}>↑ {t("맨 위로")}</button>
      )}
    </div>
  );
}
