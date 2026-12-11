<script lang="ts">
  import { useAdminInstanceRequestBody } from '$lib/query/admin'
  import Spinner from '$lib/ui/spinner.svelte'
  import {
    bodySummary,
    decodeChunk,
    renderHex,
    renderText,
    type TranscriptMode,
  } from './instances-model'

  type Props = {
    instanceId: string
    requestId: string
  }

  let { instanceId, requestId }: Props = $props()

  const bodyQuery = useAdminInstanceRequestBody(
    () => instanceId,
    () => requestId
  )
  const body = $derived(bodyQuery.data)
  let mode = $state<TranscriptMode>('text')

  const rendered = $derived.by(() => {
    if (!body) return ''
    const bytes = decodeChunk(body.data)
    return mode === 'hex' ? renderHex(bytes) : renderText(bytes)
  })
</script>

<request-body>
  {#if bodyQuery.isPending}
    <body-status><Spinner /> Loading the body...</body-status>
  {:else if bodyQuery.isError}
    <body-status
      >{bodyQuery.error?.message ?? "Couldn't load the body."}</body-status
    >
  {:else if !body}
    <body-status>No body was recorded for this request.</body-status>
  {:else}
    <body-head>
      <span>{bodySummary(body)}</span>
      <mode-tabs role="tablist" aria-label="Body format">
        {#each [{ value: 'text', label: 'Text' }, { value: 'hex', label: 'Hex' }] as const as option (option.value)}
          <button
            type="button"
            role="tab"
            aria-selected={mode === option.value}
            data-selected={mode === option.value || undefined}
            onclick={() => (mode = option.value)}
          >
            {option.label}
          </button>
        {/each}
      </mode-tabs>
    </body-head>
    <pre data-mode={mode}>{rendered}</pre>
  {/if}
</request-body>

<style>
  request-body {
    display: flex;
    flex-direction: column;
    gap: var(--space-3xs);
    min-inline-size: 0;
  }

  body-status {
    display: inline-flex;
    align-items: center;
    gap: var(--space-3xs);
    color: var(--foreground-l3);
  }

  body-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-2xs);
    color: var(--foreground-l3);
  }

  mode-tabs {
    display: flex;
    gap: var(--space-3xs);
    padding: 0.125rem;
    background: var(--background-l3);
    border-radius: var(--radius-md);

    button {
      padding: 0.125rem var(--space-xs);
      color: var(--foreground-l3);
      font-size: var(--step--2);
      background: transparent;
      border: none;
      border-radius: var(--radius-sm);
      cursor: pointer;

      &:hover {
        color: var(--foreground-l1);
      }

      &[data-selected] {
        color: var(--foreground-l0);
        background: var(--background-l5);
      }
    }
  }

  pre {
    max-block-size: 16rem;
    margin: 0;
    padding: var(--space-3xs) var(--space-2xs);
    overflow: auto;
    color: var(--foreground-l1);
    font-family: var(--font-mono);
    font-size: var(--step--1);
    white-space: pre-wrap;
    word-break: break-all;
    background: var(--background-l3);
    border-radius: var(--radius-md);

    &[data-mode='hex'] {
      white-space: pre;
      word-break: normal;
    }
  }
</style>
