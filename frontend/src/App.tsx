import { useRoute } from './shared/route'
import { ToastProvider } from './shared/ui'
import { ProjectsPage } from './features/projects/ProjectsPage'
import { SessionGate } from './features/session/SessionGate'
import { ProjectShell } from './features/workspace/ProjectShell'

export default function App() {
  const [{ projectId }] = useRoute()
  return <ToastProvider><SessionGate>
    {projectId ? <ProjectShell projectId={projectId} /> : <ProjectsPage />}
  </SessionGate></ToastProvider>
}
