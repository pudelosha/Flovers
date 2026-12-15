import { useEffect } from "react";
import { useLocation } from "react-router-dom";

function scrollToLocation(hash) {
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      let fragment = hash?.slice(1) || "";
      try {
        fragment = decodeURIComponent(fragment);
      } catch {
        fragment = "";
      }
      const target = (fragment && document.getElementById(fragment)) || document.getElementById("page-top");
      if (target && typeof target.scrollIntoView === "function") {
        target.scrollIntoView({ block: "start", behavior: "auto" });
        if (typeof target.focus === "function") target.focus({ preventScroll: true });
      } else {
        window.scrollTo({ top: 0, left: 0, behavior: "auto" });
      }
    });
  });
}

export default function ScrollToTop() {
  const location = useLocation();

  useEffect(() => {
    scrollToLocation(location.hash);
  }, [location.pathname, location.key, location.hash]);

  return null;
}
