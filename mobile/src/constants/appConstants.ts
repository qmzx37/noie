import { environmentEndpoint } from "./runtimeEnvironment";
export const API_BASE_URL = environmentEndpoint("api", "https://noie-backend.onrender.com")!;

export const TRACE_REMINDER_OPTIONS = [
  { value: "none", label: "\uc5c6\uc74c" },
  { value: "on_time", label: "\uc2dc\uac04\uc5d0 \ub9de\ucdb0" },
  { value: "10m", label: "10\ubd84 \uc804" },
  { value: "30m", label: "30\ubd84 \uc804" },
  { value: "1h", label: "1\uc2dc\uac04 \uc804" },
];
