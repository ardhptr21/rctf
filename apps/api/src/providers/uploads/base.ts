import type { Hono } from 'hono'
import type { AppEnv } from '../../lib/app-env'
import { BaseProvider } from '../base'

export const encodeKey = (key: string): string => {
  const components = key.split('/')
  return components.map(encodeURIComponent).join('/')
}

export interface FileInfo {
  url: string | null
  size: number | null
}

export abstract class UploadProvider extends BaseProvider {
  abstract startupWebPart(app: Hono<AppEnv>): Promise<void>

  abstract uploadFile: (data: Buffer, key: string) => Promise<string>
  abstract deleteFile: (key: string) => Promise<void>
  abstract getFileUrl: (key: string) => Promise<string | null>
  abstract getFileInfo: (key: string) => Promise<FileInfo>

  // A response serving a file this provider stores and rCTF itself serves,
  // given its URL, or null when rCTF doesn't serve it (files on S3, GCS or
  // any other host are fetched from there instead).
  async serveFile(_url: string): Promise<Response | null> {
    return null
  }

  private getAttachmentKey(hash: string, name: string): string {
    return `${hash}/${name}`
  }

  private getAvatarKey(
    teamId: string,
    contentHash: string,
    fileExtension: string
  ): string {
    return `avatars/${teamId}/${contentHash}.${fileExtension}`
  }

  async uploadAttachment(data: Buffer, name: string): Promise<string> {
    const hash = new Bun.SHA256().update(data).digest('hex')
    return this.uploadFile(data, this.getAttachmentKey(hash, name))
  }

  async getAttachmentUrl(sha256: string, name: string): Promise<string | null> {
    return this.getFileUrl(this.getAttachmentKey(sha256, name))
  }

  async getAttachmentInfo(sha256: string, name: string): Promise<FileInfo> {
    return this.getFileInfo(this.getAttachmentKey(sha256, name))
  }

  async uploadAvatar(
    data: Buffer,
    teamId: string,
    fileExtension: string,
    previousUrl: string | null
  ): Promise<string> {
    if (previousUrl) {
      const oldKey = this.extractKeyFromUrl(previousUrl)
      if (oldKey) {
        await this.deleteFile(oldKey)
      }
    }

    const contentHash = new Bun.SHA256().update(data).digest('hex')
    return this.uploadFile(
      data,
      this.getAvatarKey(teamId, contentHash, fileExtension)
    )
  }

  async deleteAvatar(url: string): Promise<void> {
    const key = this.extractKeyFromUrl(url)
    if (key) {
      await this.deleteFile(key).catch(() => {})
    }
  }

  protected extractKeyFromUrl(url: string): string | null {
    const match = url.match(/\/uploads\/(.+)$/)
    return match ? decodeURIComponent(match[1]!) : null
  }
}
