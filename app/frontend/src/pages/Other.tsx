import { ArrowRight, FileText, Folder, FolderPlus, Search } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, type KnowledgeOverview } from "../api";
import { demoKnowledge } from "../demo";
import type { Monitor } from "../store";
import { Callout, Empty, Panel, sample } from "../ui";

const sizeLabel = (bytes: number) =>
  bytes < 1024
    ? `${bytes} B`
    : bytes < 1024 * 1024
      ? `${Math.round(bytes / 1024)} KB`
      : `${(bytes / (1024 * 1024)).toFixed(1).replace(".", ",")} MB`;

export function Files({ m }: { m: Monitor }) {
  const [data, setData] = useState<KnowledgeOverview | null>(
    m.preview ? demoKnowledge : null,
  );
  const [working, setWorking] = useState(false);
  const [profiles, setProfiles] = useState<Record<number, string>>({});
  const folder = m.storage?.files_dir;
  const refresh = useCallback(async () => {
    if (m.preview) {
      setData(demoKnowledge);
      return;
    }
    if (!m.connected) return;
    try {
      const value = await api<KnowledgeOverview>(
        `/knowledge?query=${encodeURIComponent(m.query)}`,
      );
      setData(value);
      setProfiles(
        Object.fromEntries(
          value.projects.map((p) => [p.front_id, p.profile || p.generated_profile]),
        ),
      );
    } catch (e) {
      m.fail(e);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m.connected, m.preview, m.query]);
  useEffect(() => {
    const timer = setTimeout(() => void refresh(), 250);
    return () => clearTimeout(timer);
  }, [refresh]);

  async function createStructure() {
    setWorking(true);
    try {
      const value = await api<KnowledgeOverview>("/knowledge/structure", "POST");
      setData(value);
      m.setNotice(
        "Pastas da base de conhecimento criadas. Coloque os arquivos de cada projeto na pasta dele.",
      );
    } catch (e) {
      m.fail(e);
    } finally {
      setWorking(false);
    }
  }
  async function saveProfile(frontId: number) {
    setWorking(true);
    try {
      await api(`/knowledge/${frontId}/profile`, "PUT", {
        profile: profiles[frontId] ?? "",
      });
      m.setNotice("Perfil do projeto salvo. O Emerson usa esse resumo como contexto.");
      await refresh();
    } catch (e) {
      m.fail(e);
    } finally {
      setWorking(false);
    }
  }

  const projects = (data?.projects ?? []).filter(
    (p) => !m.front || p.front_id === m.front || p.front_id === 101,
  );
  return (
    <>
      <Panel
        title="Pasta do Monitor"
        action={
          <button className="ghost sm" onClick={() => m.setPage("Configurações")}>
            {folder ? "Alterar" : "Escolher pasta"}
            <ArrowRight size={16} />
          </button>
        }
      >
        <div className="panel-body">
          {folder ? (
            <>
              <p className="path">{folder}</p>
              <p>
                {m.storage?.last_backup
                  ? `Último backup do banco: ${new Date(m.storage.last_backup + "T12:00:00").toLocaleDateString("pt-BR")}.`
                  : "Nenhum backup gravado ainda."}{" "}
                {m.storage?.in_onedrive
                  ? "Pasta sincronizada pelo OneDrive."
                  : "Esta pasta não está no OneDrive."}
              </p>
            </>
          ) : (
            <p>
              Escolha a pasta onde o Monitor guarda backups, exportações e a
              base de conhecimento. Uma pasta do OneDrive mantém tudo na nuvem.
            </p>
          )}
        </div>
      </Panel>

      <Panel
        title="Base de conhecimento por projeto"
        action={m.preview ? sample : undefined}
      >
        <div className="panel-body">
          <p>
            Coloque os arquivos dos 4 projetos — e os pessoais — nas pastas
            abaixo, dentro de{" "}
            <strong>{data?.root ?? "Base de conhecimento"}</strong>. O Monitor
            indexa nome, tipo, tamanho e um resumo curto de cada arquivo, sem
            apagar nem mover nada. Para o Emerson vão só o perfil e os
            resumos, nunca o arquivo inteiro.
          </p>
          {!data?.exists && !m.preview && (
            <Callout>
              As pastas ainda não existem.{" "}
              <button
                className="primary sm"
                disabled={working || !folder}
                onClick={() => void createStructure()}
              >
                <FolderPlus size={16} aria-hidden /> Criar pastas dos projetos
              </button>
              {!folder && " Escolha primeiro a pasta do Monitor acima."}
            </Callout>
          )}
          <label className="search knowledge-search">
            <Search size={16} aria-hidden />
            <input
              aria-label="Buscar na base de conhecimento"
              placeholder="Buscar arquivo ou conteúdo…"
              value={m.query}
              onChange={(e) => m.setQuery(e.target.value)}
            />
          </label>
        </div>
        {projects.length ? (
          <div className="knowledge-grid">
            {projects.map((project) => (
              <section
                key={project.front_id}
                className="knowledge-project"
                aria-label={`Base de ${project.project}`}
              >
                <header>
                  <strong>
                    <Folder size={16} aria-hidden /> {project.project}
                  </strong>
                  <span className="badge">{project.count} arquivo(s)</span>
                </header>
                <p className="path small">{project.folder}</p>
                {project.files.length ? (
                  <ul className="knowledge-files">
                    {project.files.slice(0, 12).map((file) => (
                      <li key={file.relative_path}>
                        <FileText size={15} aria-hidden />
                        <span className="row-body">
                          <strong className="truncate">{file.relative_path}</strong>
                          <small className="truncate">
                            {file.type.toUpperCase()} · {sizeLabel(file.size)} ·{" "}
                            {new Date(file.modified_at).toLocaleDateString("pt-BR")}
                            {file.summary ? ` · ${file.summary}` : ""}
                          </small>
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <Empty
                    icon={Folder}
                    text={`Nenhum arquivo em ${project.project} ainda. Coloque os arquivos deste projeto nesta pasta.`}
                  />
                )}
                <label className="knowledge-profile">
                  Perfil do projeto (contexto do Emerson)
                  <textarea
                    aria-label={`Perfil de ${project.project}`}
                    rows={4}
                    value={profiles[project.front_id] ?? project.profile}
                    placeholder="Gerado dos arquivos quando houver; edite para deixar do seu jeito."
                    onChange={(e) =>
                      setProfiles((old) => ({
                        ...old,
                        [project.front_id]: e.target.value,
                      }))
                    }
                  />
                </label>
                <button
                  className="sm"
                  disabled={working || m.preview}
                  onClick={() => void saveProfile(project.front_id)}
                >
                  Salvar perfil
                </button>
              </section>
            ))}
          </div>
        ) : (
          <Empty icon={Folder} text="Carregando a base de conhecimento…" />
        )}
      </Panel>
    </>
  );
}
