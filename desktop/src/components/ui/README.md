# Shared UI components ("Ink and Paper")

Import from the folder: `import { Button, Card, PageHeader } from '../components/ui';`
Tokens live in `src/index.css`. Their contrast is checked by `tests/ui/contrast.test.ts`.

## Rules for pages

| Meaning | Use |
|---|---|
| App background / cards | `bg-paper` / `bg-surface` (or `<Card>`) |
| Text / secondary text | `text-ink` / `text-muted`. Nothing lighter than `muted`. |
| Actions, links, focus | `accent`, hover `accent-strong` |
| Verified success, and only that | `success`, `success-tint` |
| Something to check | `warning`, `warning-tint` |
| Unsafe file or failure, and only that | `danger`, `danger-tint` |
| Matched text in a snippet | `bg-highlight` |
| Decorative borders / input and checkbox borders | `border-line` / `border-control-line` |
| Paths and file names | `font-mono` |

- Sizes: `text-xs` 12, `text-sm` 14, `text-base` 16, `text-lg` 20, `text-2xl` 28. Nothing under 12px, so no `text-[10px]` or `text-[11px]`.
- Corners: `rounded-control` (6px), `rounded-card` (10px). Shadows only on dialogs.
- The private-key notice is neutral ink with a lock icon, not red.
- No new use of the `primary-*` ramp (a legacy alias; a few selected-row and hover styles still use `primary-50`) and no `slate-*`.
- Every clickable thing is at least 24 by 24px. Do not add `outline-none`: the focus ring is global.
- One `<PageHeader>` per screen (it is the page's only `<h1>`); sections use `<h2>`.
- Australian spelling in text people read. Plain words: no "PII", "OCR" or "NER" without explaining them.

## Button

Props: `variant` `'primary' | 'secondary' | 'quiet' | 'danger'` (default primary), `size` `'md' | 'sm'`, `loading`, plus all `<button>` props. `type` defaults to `"button"`. While `loading` it ignores clicks and keeps focus.

```tsx
<Button loading={busy} onClick={start}>Start processing</Button>
<Button variant="secondary" onClick={back}>Back</Button>
```

## Card

Props: `as` `'div' | 'section' | 'article'`, plus element props. Padding is `p-5`; override with `className`.

```tsx
<Card as="section" aria-labelledby="docs-h">
  <h2 id="docs-h">Documents</h2>
</Card>
```

## Alert

Props: `tone` `'info' | 'success' | 'warning' | 'danger'`, `title`, plus `<div>` props. `danger` is `role="alert"`, the others `role="status"` (override with `role`). Adds an icon and a spoken "Warning:" style prefix.

```tsx
<Alert tone="warning" title="Check these pages">scan.pdf, page 2</Alert>
```

## Badge

Props: `tone` `'neutral' | 'info' | 'success' | 'warning' | 'danger'`, `icon`. The text must carry the meaning.

```tsx
<Badge tone="warning">Common word</Badge>
```

## Checkbox

A real checkbox. Props: `label` (required), `description`, plus `<input>` props.

```tsx
<Checkbox label="Leave out headers and footers" checked={on} onChange={(e) => setOn(e.target.checked)} />
```

## Dialog

Props: `open`, `onClose`, `title`, `children`, `footer`, `size` `'md' | 'lg'`. Renders into `document.body`, traps Tab, closes on Escape, the close button and a click outside, and returns focus to the opener. Put `data-autofocus` on a control to focus it first; otherwise the dialog itself is focused.

```tsx
<Dialog open={asking} onClose={cancel} title="Delete these files?"
  footer={<><Button variant="secondary" onClick={cancel} data-autofocus>Keep them</Button>
    <Button variant="danger" onClick={remove}>Delete</Button></>}>
  <p>They cannot be recovered.</p>
</Dialog>
```

## Field, TextInput, TextArea

`Field` props: `label`, `help`, `error`, `id`, `className`. It ties label, help and error to the control inside it. Put `<TextInput>` or `<TextArea>` inside (they take normal input props). A custom control can call `useFieldProps(props)`. `required` is not added for you: pass it to the input.

```tsx
<Field label="Student name" help="First and last name" error={nameError}>
  <TextInput value={name} onChange={(e) => setName(e.target.value)} />
</Field>
```

## PageHeader

Props: `title`, `lead`, `className`. The `<h1>` takes focus when it mounts (not while a dialog is open), so put it in the screen itself, not in something that remounts while someone is typing.

```tsx
<PageHeader title="Choose documents" lead="One file, a folder, or pasted text." />
```

## Progress

Props: `label` (required), `value`, `max` (default 100), `hideLabel`. Leave `value` out when the amount of work is unknown.

```tsx
<Progress label={`Document ${done} of ${total}`} value={done} max={total} />
<Progress label="Reading your documents" />
```

## LiveRegion

Props: `message`. Invisible; reads `message` out politely when it changes. Keep it mounted and change the text. `Layout` already announces the store's `loadingMessage`.

```tsx
<LiveRegion message={`${count} items found`} />
```

## RedactionBar

The black bar. Decorative and hidden from screen readers; size it with `className`. If it stands for removed text, add `sr-only` words beside it. Use sparingly.

```tsx
<RedactionBar className="w-24" /><span className="sr-only">blacked out</span>
```

## Also

`cn(...)` joins class names, with later Tailwind classes winning. A native `<select>` is not in this set; the review screen's is `components/review/SelectInput.tsx`.

Screen and component tests start with `// @vitest-environment jsdom` and scan with `tests/helpers/a11y.ts`.
