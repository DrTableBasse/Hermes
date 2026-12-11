"use client";

import {
  Fragment,
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api/client";
import type {
  DiscordChannel,
  DiscordRole,
  StreamAlert,
  StreamAlerts as Data,
  TwitchChannel,
} from "@/lib/api/types";
import {
  MAX_MESSAGE,
  renderMessage,
  VARIABLES,
  type StreamPlatform,
} from "@/lib/streamer-message";
import { ConfirmButton } from "./confirm-button";
import { botActionErrorText, FIELD, LABEL, type Feedback } from "./form";
import { CheckButton } from "./check-button";
import { TestButton } from "./test-button";

const PLATFORMS: Record<StreamPlatform, string> = {
  twitch: "Twitch",
  youtube: "YouTube",
};

/** Valeurs d'exemple de l'aperçu : rien n'est demandé à la plateforme. */
const SAMPLE = {
  title: "Soirée découverte avec la commu",
  game: "Dead by Daylight",
};

type Props = {
  initial: Data;
  /** `null` : Hermes muet, on saisit alors les identifiants à la main. */
  channels: DiscordChannel[] | null;
  roles: DiscordRole[] | null;
};

type Draft = {
  channelId: string;
  roleId: string;
  message: string;
  enabled: boolean;
};

const draftOf = (a: StreamAlert): Draft => ({
  channelId: a.channel_id,
  roleId: a.role_id ?? "",
  message: a.message ?? "",
  enabled: a.enabled,
});

/** Texte avec le gras Discord (`**…**`) rendu ; le reste tel quel. */
function DiscordText({ text }: { text: string }) {
  const parts = text.split(/\*\*(.+?)\*\*/g);
  return (
    <>
      {parts.map((part, i) =>
        i % 2 ? (
          <strong key={i}>{part}</strong>
        ) : (
          <Fragment key={i}>{part}</Fragment>
        ),
      )}
    </>
  );
}

/** Aperçu de l'annonce telle que Discord l'affichera (valeurs d'exemple pour le titre et le jeu). */
export function AnnouncementPreview({
  platform,
  name,
  message,
  roleName,
}: {
  platform: StreamPlatform;
  name: string;
  message: string;
  roleName: string | null;
}) {
  const streamer = name.trim() || "Streamer";
  const url =
    platform === "twitch"
      ? `https://twitch.tv/${streamer.toLowerCase()}`
      : "https://www.youtube.com/watch?v=…";
  const text = renderMessage(message, platform, {
    streamer,
    title: SAMPLE.title,
    game: SAMPLE.game,
    url,
  });
  const accent =
    platform === "twitch" ? "border-l-[#9146FF]" : "border-l-[#FF0000]";
  return (
    <figure className="m-0 grid gap-2" aria-label="Aperçu de l’annonce">
      <figcaption className="text-xs text-muted">
        Aperçu (titre et jeu d’exemple)
      </figcaption>
      <div className="grid gap-2 rounded-xl bg-[rgb(12_14_26/0.6)] p-3 text-sm">
        <p className="m-0 whitespace-pre-wrap break-words">
          {roleName && (
            <span className="rounded bg-violet/25 px-1 text-violet">
              @{roleName}
            </span>
          )}
          {roleName && " "}
          <DiscordText text={text} />
        </p>
        <div
          className={`grid max-w-md gap-1 rounded-md border-l-4 ${accent} bg-white/5 p-3`}
        >
          <span className="text-xs font-semibold">{streamer}</span>
          <span className="font-semibold text-msg">{SAMPLE.title}</span>
          {platform === "twitch" && (
            <span className="text-xs text-muted">
              Jeu : {SAMPLE.game} · Spectateurs : 42
            </span>
          )}
          <div
            className="mt-1 grid aspect-video place-items-center rounded bg-black/40 text-xs text-muted"
            aria-hidden="true"
          >
            {platform === "twitch" ? "Aperçu du live" : "Miniature de la vidéo"}
          </div>
        </div>
      </div>
    </figure>
  );
}

function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: ReactNode;
  hint?: ReactNode;
}) {
  return (
    <div className="grid gap-1">
      <label className="grid gap-1">
        <span className={LABEL}>{label}</span>
        {children}
      </label>
      {hint}
    </div>
  );
}

function Logo({ src }: { src?: string | null }) {
  return src ? (
    // eslint-disable-next-line @next/next/no-img-element -- logo du CDN Twitch
    <img src={src} alt="" referrerPolicy="no-referrer" className="size-8 shrink-0 rounded-full" />
  ) : (
    <span aria-hidden="true" className="size-8 shrink-0 rounded-full bg-white/10" />
  );
}

/** Résultats de la recherche Twitch pendant la saisie ; `onPick` reçoit la chaîne choisie. */
function TwitchResults({ query, onPick }: { query: string; onPick: (c: TwitchChannel) => void }) {
  const [state, setState] = useState<{ query: string; results: TwitchChannel[] | null } | null>(null);

  useEffect(() => {
    if (query.length < 2) return;
    let stale = false;
    const timer = setTimeout(() => {
      api.admin.searchTwitch(query).then(
        (r) => !stale && setState({ query, results: r.results }),
        () => !stale && setState({ query, results: null }),
      );
    }, 400);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [query]);

  const results = query.length >= 2 && state?.query === query ? state.results : undefined;
  // La zone reste montée : les lecteurs d'écran annoncent ce qui y arrive.
  return (
    <div aria-live="polite" className="grid gap-1">
      {results === null && <p className="m-0 text-xs text-muted">Recherche indisponible : saisis le pseudo exact.</p>}
      {results?.length === 0 && <p className="m-0 text-xs text-muted">Aucune chaîne trouvée.</p>}
      {!!results?.length && (
        <>
          <span className="sr-only">
            {results.length === 1 ? "1 chaîne trouvée" : `${results.length} chaînes trouvées`}
          </span>
          <ul aria-label="Chaînes trouvées" className="m-0 grid list-none gap-1 p-0">
            {results.map((c) => (
              <li key={c.login}>
                <button
                  type="button"
                  onClick={() => onPick(c)}
                  className="flex w-full items-center gap-3 rounded-lg border border-line px-3 py-2 text-left text-sm hover:bg-white/10"
                >
                  <Logo src={c.avatar} />
                  <span className="min-w-0 break-all">
                    <strong>{c.name}</strong> <span className="text-muted">@{c.login}</span>
                  </span>
                  {c.live && <span className="ml-auto shrink-0 text-xs text-orange">● En direct</span>}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

/**
 * Streamers suivis (droit `streamers.manage`) : liste, ajout, modification (salon, rôle, message, pause), retrait.
 * Le bot valide et écrit ; après chaque action réussie la liste est relue.
 */
export function StreamersAdmin({ initial, channels, roles }: Props) {
  const [data, setData] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);

  const [platform, setPlatform] = useState<StreamPlatform>("twitch");
  const [channel, setChannel] = useState("");
  const [picked, setPicked] = useState<TwitchChannel | null>(null);
  const [target, setTarget] = useState("");
  const [role, setRole] = useState("");
  const [message, setMessage] = useState("");

  const editTitle = useRef<HTMLHeadingElement>(null);
  const channelInput = useRef<HTMLInputElement>(null);
  const ids = useId();

  useEffect(() => {
    if (editing !== null) editTitle.current?.focus();
  }, [editing]);

  const textChannels = channels?.filter((c) => c.type === "text") ?? null;
  const channelName = (id: string) =>
    `#${channels?.find((c) => c.id === id)?.name ?? id}`;
  const roleLabel = (id: string | null) =>
    id ? (roles?.find((r) => r.id === id)?.name ?? id) : null;

  async function run(
    action: () => Promise<unknown>,
    done: string,
    after?: () => void,
  ) {
    if (busy) return;
    setBusy(true);
    setFeedback(null);
    try {
      await action();
      after?.();
      setFeedback({ kind: "ok", text: done });
    } catch (e) {
      setFeedback({ kind: "error", text: botActionErrorText(e) });
      setBusy(false);
      return;
    }
    try {
      setData(await api.admin.streamAlerts());
    } catch {
      // L'action a réussi : ne pas la faire passer pour un échec.
      setFeedback({
        kind: "ok",
        text: `${done} Recharge la page pour voir l’état à jour.`,
      });
    } finally {
      setBusy(false);
    }
  }

  const submit = (action: () => void) => (e: FormEvent) => {
    e.preventDefault();
    action();
  };

  const update = (a: StreamAlert, d: Draft, done: string) =>
    run(
      () =>
        api.admin.updateStreamAlert(a.id, {
          discord_channel_id: d.channelId,
          role_id: d.roleId || null,
          message: d.message.trim() || null,
          enabled: d.enabled,
        }),
      done,
      () => {
        setEditing(null);
        setDraft(null);
      },
    );

  const channelSelect = (value: string, onChange: (v: string) => void) =>
    textChannels ? (
      <select
        className={FIELD}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        <option value="">— Choisir —</option>
        {textChannels.map((c) => (
          <option key={c.id} value={c.id}>
            #{c.name}
          </option>
        ))}
      </select>
    ) : (
      <input
        className={FIELD}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        inputMode="numeric"
      />
    );

  const roleSelect = (value: string, onChange: (v: string) => void) => (
    <select
      className={FIELD}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">Aucun</option>
      {roles?.map((r) => (
        <option key={r.id} value={r.id}>
          @{r.name}
        </option>
      ))}
    </select>
  );

  const messageField = (
    id: string,
    value: string,
    onChange: (v: string) => void,
  ) => (
    <Field
      label="Message de l’annonce"
      hint={
        <span id={id} className="text-xs text-muted">
          Vide : message par défaut. Variables :{" "}
          {VARIABLES.map((v, i) => (
            <Fragment key={v.key}>
              {i > 0 && ", "}
              <code>{v.key}</code> ({v.label})
            </Fragment>
          ))}
          . {value.length}/{MAX_MESSAGE}
        </span>
      }
    >
      <textarea
        className={`${FIELD} min-h-24`}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        maxLength={MAX_MESSAGE}
        aria-describedby={id}
        placeholder="🔴 {streamer} lance un live : {titre} !"
      />
    </Field>
  );

  return (
    <div className="grid gap-6">
      <p
        role="status"
        className={`m-0 min-h-5 text-sm ${feedback?.kind === "error" ? "text-orange" : "text-msg"}`}
      >
        {feedback?.text}
      </p>

      {!data.twitch.configured && (
        <p className="m-0 text-sm text-muted">
          Les clés Twitch ne sont pas enregistrées : aucun live Twitch n’est
          annoncé. Un administrateur les saisit dans Réglages.
        </p>
      )}

      <Panel
        as="section"
        aria-labelledby="streamers-list"
        className="grid content-start gap-4"
      >
        <h2
          id="streamers-list"
          className="m-0 font-display text-xl font-semibold"
        >
          Streamers suivis
        </h2>
        {data.alerts.length === 0 ? (
          <p className="m-0 text-sm text-muted">
            Aucun streamer pour l’instant.
          </p>
        ) : (
          <ul className="m-0 grid list-none gap-3 p-0">
            {data.alerts.map((a) => (
              <li key={a.id} className="grid gap-3 border-t border-line pt-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  {a.platform === "twitch" && <Logo src={a.avatar} />}
                  <div className="grid min-w-0 flex-[1_1_12rem] gap-1 text-sm">
                    <span className="break-all">
                      {PLATFORMS[a.platform]} · <strong>{a.name}</strong> →{" "}
                      {channelName(a.channel_id)}
                      {a.role_id ? ` · @${roleLabel(a.role_id)}` : ""}
                      {!a.enabled && (
                        <span className="ml-2 rounded bg-orange/20 px-1.5 text-orange">
                          En pause
                        </span>
                      )}
                    </span>
                    <span className="truncate text-muted">
                      {a.message ?? "Message par défaut"}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busy}
                      aria-expanded={editing === a.id}
                      onClick={() => {
                        if (editing === a.id) {
                          setEditing(null);
                          setDraft(null);
                        } else {
                          setEditing(a.id);
                          setDraft(draftOf(a));
                        }
                      }}
                    >
                      {editing === a.id ? "Fermer" : "Modifier"}
                    </Button>
                    {editing !== a.id && (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={busy}
                        onClick={() =>
                          update(
                            a,
                            { ...draftOf(a), enabled: !a.enabled },
                            a.enabled
                              ? `${a.name} : annonces en pause.`
                              : `${a.name} : annonces reprises.`,
                          )
                        }
                      >
                        {a.enabled ? "Mettre en pause" : "Reprendre"}
                      </Button>
                    )}
                    <ConfirmButton
                      question={`Retirer ${a.name} ?`}
                      confirmLabel="Retirer"
                      disabled={busy}
                      onConfirm={() =>
                        run(
                          () => api.admin.removeStreamAlert(a.id),
                          `${a.name} retiré.`,
                        )
                      }
                    >
                      Retirer
                    </ConfirmButton>
                  </div>
                </div>

                {editing !== a.id && (
                  <div className="grid gap-1">
                    <CheckButton
                      key={`${a.channel_id}:${a.role_id}:${a.enabled}`}
                      target={`stream:${a.id}`}
                      name={`Fiche de ${a.name}`}
                    />
                    <TestButton
                      target={`stream:${a.id}`}
                      name={`Annonce de ${a.name}`}
                      quiet={a.id !== data.alerts.find((x) => x.id !== editing)?.id}
                    />
                  </div>
                )}

                {editing === a.id && draft && (
                  <form
                    aria-label={`Modifier ${a.name}`}
                    className="grid gap-4 lg:grid-cols-2"
                    onSubmit={submit(() => {
                      if (!draft.channelId) return;
                      void update(a, draft, `${a.name} : fiche enregistrée.`);
                    })}
                  >
                    <div className="grid content-start gap-3">
                      <h3
                        ref={editTitle}
                        tabIndex={-1}
                        className="m-0 font-semibold"
                      >
                        Modifier {a.name}
                      </h3>
                      <Field label="Salon de l’annonce">
                        {channelSelect(draft.channelId, (v) =>
                          setDraft({ ...draft, channelId: v }),
                        )}
                      </Field>
                      <Field label="Rôle à mentionner">
                        {roleSelect(draft.roleId, (v) =>
                          setDraft({ ...draft, roleId: v }),
                        )}
                      </Field>
                      {messageField(`${ids}-edit`, draft.message, (v) =>
                        setDraft({ ...draft, message: v }),
                      )}
                      <label className="flex items-center gap-2 text-sm">
                        <input
                          type="checkbox"
                          checked={draft.enabled}
                          onChange={(e) =>
                            setDraft({ ...draft, enabled: e.target.checked })
                          }
                        />
                        Annonces actives
                      </label>
                      <div className="flex flex-wrap gap-2">
                        <Button
                          type="submit"
                          size="sm"
                          disabled={busy || !draft.channelId}
                        >
                          Enregistrer
                        </Button>
                      </div>
                    </div>
                    <AnnouncementPreview
                      platform={a.platform}
                      name={a.name}
                      message={draft.message}
                      roleName={roleLabel(draft.roleId || null)}
                    />
                  </form>
                )}
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel
        as="section"
        aria-labelledby="streamers-add"
        className="grid content-start gap-4"
      >
        <h2
          id="streamers-add"
          className="m-0 font-display text-xl font-semibold"
        >
          Ajouter un streamer
        </h2>
        <form
          className="grid gap-4 lg:grid-cols-2"
          onSubmit={submit(() => {
            if (!channel.trim() || !target) return;
            void run(
              () =>
                api.admin.addStreamAlert({
                  platform,
                  channel: channel.trim(),
                  discord_channel_id: target,
                  role_id: role || null,
                  message: message.trim() || null,
                }),
              "Streamer ajouté.",
              () => {
                setChannel("");
                setPicked(null);
                setMessage("");
              },
            );
          })}
        >
          <div className="grid content-start gap-3">
            <Field label="Plateforme">
              <select
                className={FIELD}
                value={platform}
                onChange={(e) => setPlatform(e.target.value as StreamPlatform)}
              >
                <option value="twitch">Twitch</option>
                <option value="youtube">YouTube</option>
              </select>
            </Field>
            <Field label="Chaîne">
              <input
                ref={channelInput}
                className={FIELD}
                value={channel}
                onChange={(e) => {
                  setChannel(e.target.value);
                  setPicked(null);
                }}
                placeholder={
                  platform === "twitch"
                    ? "pseudo Twitch"
                    : "youtube.com/channel/UC…"
                }
                maxLength={200}
                spellCheck={false}
                autoComplete="off"
              />
            </Field>
            {platform === "twitch" &&
              (picked && picked.login === channel ? (
                <p data-testid="twitch-selected" className="m-0 flex items-center gap-3 text-sm">
                  <Logo src={picked.avatar} />
                  <span className="break-all">
                    Chaîne choisie : <strong>{picked.name}</strong>
                  </span>
                </p>
              ) : (
                <TwitchResults
                  query={channel.trim()}
                  onPick={(c) => {
                    setPicked(c);
                    setChannel(c.login);
                    channelInput.current?.focus(); // le bouton choisi disparaît avec la liste
                  }}
                />
              ))}
            <Field label="Salon de l’annonce">
              {channelSelect(target, setTarget)}
            </Field>
            <Field label="Rôle à mentionner">{roleSelect(role, setRole)}</Field>
            {messageField(`${ids}-add`, message, setMessage)}
            <div>
              <Button
                type="submit"
                size="sm"
                disabled={busy || !channel.trim() || !target}
              >
                Ajouter le streamer
              </Button>
            </div>
          </div>
          <AnnouncementPreview
            platform={platform}
            name={
              platform === "twitch"
                ? channel.trim().replace(/^.*twitch\.tv\//i, "")
                : ""
            }
            message={message}
            roleName={roleLabel(role || null)}
          />
        </form>
      </Panel>
    </div>
  );
}
