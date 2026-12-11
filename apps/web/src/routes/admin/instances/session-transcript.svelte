<script lang="ts">
  import { useAdminInstanceSessionTranscript } from '$lib/query/admin'
  import { toast } from '$lib/toast'
  import Button from '$lib/ui/button.svelte'
  import Spinner from '$lib/ui/spinner.svelte'
  import {
    formatOffset,
    renderChunk,
    transcriptToText,
    type TranscriptMode,
  } from './instances-model'

  type Props = {
    instanceId: string
    sessionId: string
    // changes when the connection has sent more since it was loaded
    version: string
    mode: TranscriptMode
  }

  let { instanceId, sessionId, version, mode }: Props = $props()

  const transcriptQuery = useAdminInstanceSessionTranscript(
    () => instanceId,
    () => sessionId,
    () => version
  )
  const transcript = $derived(transcriptQuery.data?.transcript ?? [])

  async function copyTranscript() {
    try {
      await navigator.clipboard.writeText(transcriptToText(transcript, mode))
      toast.success('Transcript copied.')
    } catch {
      toast.error('Could not copy the transcript.')
    }
  }
</script>

<transcript-head>
  <span>Transcript</span>
  {#if transcript.length > 0}
    <Button size="sm" variant="secondary" onclick={copyTranscript}>Copy</Button>
  {/if}
</transcript-head>
<transcript>
  {#if transcriptQuery.isPending}
    <muted><Spinner /> Loading the transcript...</muted>
  {:else if transcriptQuery.isError}
    <muted
      >{transcriptQuery.error?.message ??
        "Couldn't load the transcript."}</muted
    >
  {:else if !transcriptQuery.data}
    <muted>This connection is no longer kept.</muted>
  {:else}
    {#each transcript as chunk, i (i)}
      <chunk data-dir={chunk.dir}>
        <chunk-head>
          <strong>{chunk.dir === 'in' ? 'Client' : 'Challenge'}</strong>
          <span>{formatOffset(chunk.t)}</span>
        </chunk-head>
        <pre data-mode={mode}>{renderChunk(chunk, mode)}</pre>
      </chunk>
    {:else}
      <muted>Nothing was sent either way.</muted>
    {/each}
  {/if}
</transcript>

<style>
  transcript-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-block: var(--space-s) var(--space-2xs);
    color: var(--foreground-l3);
  }

  transcript {
    display: flex;
    flex-direction: column;
    gap: var(--space-2xs);
    max-block-size: 24rem;
    overflow: auto;
  }

  chunk {
    display: block;
    padding: var(--space-3xs) var(--space-2xs);
    background: var(--background-l3);
    border-radius: var(--radius-md);

    &[data-dir='out'] {
      background: var(--background-l1);
      border: 1px solid var(--border);
    }
  }

  chunk-head {
    display: flex;
    gap: var(--space-2xs);
    color: var(--foreground-l4);
    font-size: var(--step--2);

    strong {
      color: var(--foreground-l2);
      font-weight: 600;
    }
  }

  chunk[data-dir='in'] chunk-head strong {
    color: var(--foreground-sky-l1);
  }

  pre {
    margin: 0;
    color: var(--foreground-l1);
    font-family: var(--font-mono);
    font-size: var(--step--1);
    white-space: pre-wrap;
    word-break: break-all;

    &[data-mode='hex'] {
      overflow-x: auto;
      white-space: pre;
      word-break: normal;
    }
  }

  muted {
    display: inline-flex;
    align-items: center;
    gap: var(--space-3xs);
    color: var(--foreground-l4);
    font-size: var(--step--1);
  }
</style>
