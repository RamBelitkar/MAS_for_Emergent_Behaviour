import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles/tokens.css";
import "./styles/app.css";
import "./styles/pixel.css";
import { App } from "./app/App";
import { Setup } from "./features/setup/Setup";

// The installed app shows the setup screen until this PC has imported (or created) its setup file.
function Root() {
  const [mode, setMode] = useState<"town" | "setup" | null>(null);
  useEffect(() => { void window.mas.app.info().then((i) => setMode(i.mode)); }, []);
  if (mode === null) return null;
  return mode === "setup" ? <Setup /> : <App />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
