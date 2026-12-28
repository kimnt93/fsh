import { GalleryIndex, GalleryState } from "../gallery/Gallery";
import { Prototype } from "./Prototype";
import { useLocation } from "./router";
import { useTheme } from "./theme";

export function App() {
  const place = useLocation();
  const [theme, setTheme] = useTheme();
  const [section, screen, state = ""] = place.path.split("/").filter(Boolean);
  if (section === "gallery") {
    if (screen === undefined) {
      return <GalleryIndex />;
    }
    return <GalleryState screen={screen} state={state} />;
  }
  return <Prototype place={place} theme={theme} onTheme={setTheme} />;
}
