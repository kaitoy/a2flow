---
paths:
  - "frontend/**/*.{ts,tsx}"
---

# Frontend Implementation Patterns

Conventions for organizing and testing the Next.js frontend. Paths below are relative to `frontend/`.

## Project structure

```
scripts/
├── generate-a2ui-catalog.mjs  # Writes basic_catalog.json from @a2ui/web_core at build time (predev/prebuild)
└── copy-scalar-bundle.mjs     # Copies @scalar/api-reference's browser bundle to public/scalar/ for /api-doc (predev/prebuild, gitignored)
src/
├── app/
│   ├── layout.tsx        # Root layout — wraps tree in StoreProvider
│   ├── (chat)/, (admin)/, workflows/, …  # Route groups and pages
│   └── globals.css       # Tailwind directives
├── components/
│   ├── Chat.tsx          # Top-level chat screen
│   ├── MessageList.tsx   # Scrollable message history
│   ├── MessageBubble.tsx # Individual message bubble (text or A2UI)
│   ├── A2uiRenderer.tsx  # A2UI surface renderer
│   └── ChatInput.tsx     # Textarea with Enter-to-send
├── generated/
│   └── basic_catalog.json     # Generated at build time (gitignored)
├── hooks/
│   └── useChat.ts        # Session init + SSE streaming logic
├── store/
│   ├── chatSlice.ts      # Redux slice (messages, session, streaming state)
│   ├── index.ts          # Store configuration
│   ├── hooks.ts          # Typed useAppDispatch / useAppSelector
│   └── provider.tsx      # Client-side Redux Provider
└── lib/
    └── api.ts            # listSessions(), createChatAgent() with A2UIMiddleware; generated fetch SDK (`@/generated/api/sdk.gen`) + `unwrap()`; credentials + X-CSRF-Token via request interceptor; 401 → /login
```

## GUI text

Every string a person reads comes from the catalogs in `src/i18n/messages/`:

| Where the text is | Use |
|---|---|
| A component or hook | `const t = useT();` then `t("key", { name })` |
| A sentence with a link or `<code>` in it | `t.rich("key", { link: <Link … /> })` |
| A module-level constant | The key as the value, translated where it is painted. `Select`, `CheckboxGroup`, `SegmentedControl`, `ChipRow`, `FormField`'s `error` and `DataTable`'s `header` already do this with `t.maybe` |
| A Zod schema | The key as the message |
| Code outside React that runs in the browser | `getActiveTranslator()`, never on the server |
| A backend status value | `translateStatus(value, t)`, with the value under `status.` in the catalog |
| `Intl` and `toLocale*` calls | Pass `t.locale` |

Without a provider `useT()` returns English, so tests need no setup and assert on English text. A schema's messages are keys, so a test reading them from the schema directly asserts the key.

## Testing

Unit tests are implemented with [Vitest](https://vitest.dev/), [Testing Library](https://testing-library.com/), and [MSW](https://mswjs.io/).

### Test structure

| Tool | Purpose |
|---|---|
| Vitest | Test runner |
| @testing-library/react | Rendering and assertions for components and hooks |
| @testing-library/user-event | User interaction simulation |
| MSW (Mock Service Worker) | Backend API mocking |
| fast-check | Property-based tests, the first choice for logic |

Test files live next to the source files they cover, named `*.test.ts(x)`.

Test the logic in `src/lib/` and `src/store/` with properties first (see root `CLAUDE.md` "Property-based tests first"; how-to in [frontend/README.md](../../frontend/README.md#property-based-tests)). When a component holds logic worth a property, move it into a pure function there rather than rendering the component a hundred times.

New UI components must ship with a co-located `*.test.tsx` in the same change — not just when modifying existing markup (see root `CLAUDE.md` "Keeping tests in sync" for the modification-time rule).

Shared test infrastructure (custom renderer, MSW server, mocks) lives under `src/test/`:

```
src/test/
├── setup.ts           # Global setup (MSW server, jest-dom matchers)
├── test-utils.tsx     # Custom render wrapped in Redux Provider
├── mocks/
│   ├── next-navigation.ts  # Stub for next/navigation
│   └── next-font.ts        # Stub for next/font/google
└── msw/
    ├── handlers.ts    # MSW request handlers for the backend API
    └── server.ts      # MSW server instance
```

### Mocking strategy

- **Backend REST API** — intercepted via MSW
- **Agent streaming** (`/agent` endpoint) — `HttpAgent` from `@ag-ui/client` is mocked at the module level (SSE streaming is not practical to simulate with MSW in a headless DOM)
- **`next/navigation`** — replaced with a stub via `resolve.alias` in `vitest.config.ts`
- **`@a2ui/react` / `@a2ui/web_core`** — mocked per test file with `vi.mock()` at the `A2uiRenderer` boundary to avoid the complex dependency chain
