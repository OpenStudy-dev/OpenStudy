# OpenStudy frontend

Vite + React 19 + TypeScript + Tailwind + shadcn/ui. Server state goes through
React Query; the API client is in `src/lib`.

```bash
pnpm install
echo "VITE_API_BASE_URL=http://localhost:8000" > .env.local
pnpm dev             # http://localhost:5173, needs the backend running
```

| Command | What it does |
|---|---|
| `pnpm build` | Type-check and build the full app into `dist/` |
| `pnpm build:landing` | Build only the static landing page into `dist-landing/` |
| `pnpm lint` | ESLint |

Setup for the whole stack is in [INSTALL.md](../INSTALL.md), contribution notes
in [CONTRIBUTING.md](../CONTRIBUTING.md).
