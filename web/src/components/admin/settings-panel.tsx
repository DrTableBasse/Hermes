"use client"

import { useState } from "react"
import type { DiscordChannel, DiscordRole, SettingGroup } from "@/lib/api/types"
import { SettingField } from "./setting-field"
import { SettingSection } from "./setting-row"

type Props = {
  groups: SettingGroup[]
  channels: DiscordChannel[] | null
  roles: DiscordRole[] | null
  /** Propriétaire ou admin : seuls à pouvoir modifier les réglages `admin_only`. */
  isAdmin: boolean
}

/** Réglages du serveur : une section par groupe du registre, une ligne par réglage. */
export function SettingsPanel({ groups, channels: initialChannels, roles, isAdmin }: Props) {
  // Un salon créé depuis un champ devient choisissable dans les autres.
  const [channels, setChannels] = useState(initialChannels)
  const added = (channel: DiscordChannel) =>
    setChannels(list => (list && !list.some(c => c.id === channel.id) ? [...list, channel] : list))

  return (
    <div className="grid gap-8">
      {groups.map(group => (
        <SettingSection key={group.name} id={`group-${group.name}`} title={group.name}>
          {group.items.map(item => (
            <SettingField
              key={item.key}
              item={item}
              channels={channels}
              roles={roles}
              onChannelCreated={added}
              readOnly={item.admin_only && !isAdmin}
            />
          ))}
        </SettingSection>
      ))}
    </div>
  )
}
