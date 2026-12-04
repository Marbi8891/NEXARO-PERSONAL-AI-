package com.nexaro.mobile

import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.Alignment
import com.nexaro.mobile.core.network.ApiException
import com.nexaro.mobile.core.network.NexaroApi
import com.nexaro.mobile.core.network.NexaroAgent
import com.nexaro.mobile.core.network.NexaroConversation
import com.nexaro.mobile.core.network.NexaroMessage
import com.nexaro.mobile.core.network.NexaroModel
import com.nexaro.mobile.core.network.NexaroProject
import com.nexaro.mobile.core.network.NexaroProjectDetail
import com.nexaro.mobile.core.network.NexaroFile
import com.nexaro.mobile.core.network.NexaroUser
import com.nexaro.mobile.feature.BrowseItem
import com.nexaro.mobile.feature.BrowseScreen
import com.nexaro.mobile.feature.ChatMessage
import com.nexaro.mobile.feature.ChatScreen
import com.nexaro.mobile.feature.LoginScreen
import com.nexaro.mobile.feature.ProjectsScreen
import com.nexaro.mobile.feature.ProjectDetailScreen
import com.nexaro.mobile.feature.FilesScreen
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

private enum class MobileSection { CHAT, HISTORY, MODELS, AGENTS, PROJECTS, PROJECT_DETAIL, FILES }

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { MaterialTheme { NEXAROApp() } }
    }
}

@androidx.compose.runtime.Composable
private fun NEXAROApp() {
    val context = LocalContext.current.applicationContext
    val api = remember(context) { NexaroApi(context) }
    val scope = rememberCoroutineScope()
    var serverUrl by remember { mutableStateOf(api.savedServerUrl()) }
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var user by remember { mutableStateOf<NexaroUser?>(null) }
    var input by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var restoring by remember { mutableStateOf(true) }
    var streaming by remember { mutableStateOf(false) }
    var conversationId by remember { mutableStateOf<String?>(null) }
    var activeProjectId by remember { mutableStateOf<String?>(null) }
    var activeProjectName by remember { mutableStateOf<String?>(null) }
    var selectedAgent by remember { mutableStateOf("general") }
    var selectedModel by remember { mutableStateOf("auto") }
    var section by remember { mutableStateOf(MobileSection.CHAT) }
    val messages = remember { mutableStateListOf<ChatMessage>() }
    val conversations = remember { mutableStateListOf<NexaroConversation>() }
    val models = remember { mutableStateListOf<NexaroModel>() }
    val agents = remember { mutableStateListOf<NexaroAgent>() }
    val projects = remember { mutableStateListOf<NexaroProject>() }
    val files = remember { mutableStateListOf<NexaroFile>() }
    var filesProjectId by remember { mutableStateOf<String?>(null) }
    var filesProjectName by remember { mutableStateOf<String?>(null) }
    var filesReturnSection by remember { mutableStateOf(MobileSection.CHAT) }
    var selectedProject by remember { mutableStateOf<NexaroProjectDetail?>(null) }

    fun reportApiError(error: Exception, fallback: String) {
        if (error is ApiException && error.statusCode == 401) {
            api.clearLocalSession()
            user = null
            conversationId = null
            status = "La sesión ha caducado. Inicia sesión de nuevo."
        } else {
            status = error.message ?: fallback
        }
    }

    suspend fun refreshCatalogs() {
        try {
            val foundAgents = api.agents()
            agents.clear()
            agents.addAll(foundAgents)
        } catch (error: Exception) {
            reportApiError(error, "No se han podido cargar los agentes.")
            if (user == null) return
        }
        try {
            val foundModels = api.models()
            models.clear()
            models.addAll(foundModels)
        } catch (error: Exception) {
            reportApiError(error, "No se han podido cargar los modelos.")
        }
    }

    androidx.compose.runtime.LaunchedEffect(Unit) {
        if (serverUrl.isNotBlank()) {
            try {
                api.configure(serverUrl)
                user = api.currentUser()
                refreshCatalogs()
            } catch (error: ApiException) {
                if (error.statusCode == 401) {
                    status = "La sesión anterior ha caducado. Inicia sesión de nuevo."
                } else {
                    status = error.message
                }
            } catch (error: Exception) {
                status = error.message ?: "No se ha podido restaurar la sesión."
            }
        }
        restoring = false
    }

    val login: () -> Unit = {
        busy = true
        status = ""
        scope.launch {
            try {
                api.configure(serverUrl)
                user = api.login(email, password)
                password = ""
                section = MobileSection.CHAT
                refreshCatalogs()
            } catch (error: Exception) {
                status = error.message ?: "No se ha podido iniciar sesión."
                api.clearLocalSession()
            } finally {
                busy = false
            }
        }
    }

    val logout: () -> Unit = {
        busy = true
        scope.launch {
            try {
                api.logout()
            } catch (error: Exception) {
                status = error.message ?: "No se ha podido contactar con el servidor."
            } finally {
                api.clearLocalSession()
                user = null
                conversationId = null
                activeProjectId = null
                activeProjectName = null
                input = ""
                messages.clear()
                projects.clear()
                files.clear()
                filesProjectId = null
                filesProjectName = null
                filesReturnSection = MobileSection.CHAT
                selectedProject = null
                activeProjectId = null
                activeProjectName = null
                password = ""
                selectedAgent = "general"
                selectedModel = "auto"
                section = MobileSection.CHAT
                busy = false
            }
        }
    }

    val loadHistory: () -> Unit = {
        busy = true
        status = ""
        scope.launch {
            try {
                conversations.clear()
                conversations.addAll(api.conversations())
                section = MobileSection.HISTORY
            } catch (error: Exception) {
                reportApiError(error, "No se ha podido cargar el historial.")
            } finally {
                busy = false
            }
        }
    }

    val openConversation: (String) -> Unit = { id ->
        busy = true
        status = ""
        scope.launch {
            try {
                val detail = api.conversation(id)
                conversationId = detail.id
                activeProjectId = detail.projectId
                activeProjectName = detail.projectName
                messages.clear()
                messages.addAll(
                    detail.messages.map { message ->
                        ChatMessage(message.role, message.content)
                    },
                )
                selectedModel = detail.model ?: "auto"
                selectedAgent = detail.messages.lastOrNull { it.role == "assistant" }?.agent
                    ?: "general"
                if (!detail.projectId.isNullOrBlank()) {
                    val project = api.project(detail.projectId)
                    if (detail.messages.none { it.role == "assistant" }) {
                        selectedAgent = project.agent ?: "general"
                    }
                    if (detail.model.isNullOrBlank()) {
                        selectedModel = project.model ?: "auto"
                    }
                }
                section = MobileSection.CHAT
            } catch (error: Exception) {
                reportApiError(error, "No se ha podido abrir la conversación.")
            } finally {
                busy = false
            }
        }
    }

    val openModels: () -> Unit = {
        busy = true
        status = ""
        scope.launch {
            try {
                models.clear()
                models.addAll(api.models())
                section = MobileSection.MODELS
            } catch (error: Exception) {
                reportApiError(error, "No se han podido cargar los modelos.")
            } finally {
                busy = false
            }
        }
    }

    val openAgents: () -> Unit = {
        busy = true
        status = ""
        scope.launch {
            try {
                agents.clear()
                agents.addAll(api.agents())
                section = MobileSection.AGENTS
            } catch (error: Exception) {
                reportApiError(error, "No se han podido cargar los agentes.")
            } finally {
                busy = false
            }
        }
    }

    val openProjects: () -> Unit = {
        busy = true
        status = ""
        scope.launch {
            try {
                projects.clear()
                projects.addAll(api.projects())
                selectedProject = null
                section = MobileSection.PROJECTS
            } catch (error: Exception) {
                reportApiError(error, "No se han podido cargar los proyectos.")
            } finally {
                busy = false
            }
        }
    }

    val openProject: (String) -> Unit = { id ->
        busy = true
        status = ""
        scope.launch {
            try {
                selectedProject = api.project(id)
                section = MobileSection.PROJECT_DETAIL
            } catch (error: Exception) {
                reportApiError(error, "No se ha podido abrir el proyecto.")
            } finally {
                busy = false
            }
        }
    }

    val createProject: (String, String) -> Unit = { name, description ->
        busy = true
        status = ""
        scope.launch {
            try {
                api.createProject(name, description)
                projects.clear()
                projects.addAll(api.projects())
                status = "Proyecto creado."
            } catch (error: Exception) {
                reportApiError(error, "No se ha podido crear el proyecto.")
            } finally {
                busy = false
            }
        }
    }

    val openFiles: (String?, MobileSection, String?) -> Unit = { projectId, returnTo, projectName ->
        busy = true
        status = ""
        filesProjectId = projectId
        filesProjectName = projectName
        filesReturnSection = returnTo
        scope.launch {
            try {
                files.clear()
                files.addAll(api.files(projectId))
                section = MobileSection.FILES
            } catch (error: Exception) {
                reportApiError(error, "No se han podido cargar los archivos.")
            } finally {
                busy = false
            }
        }
    }

    val uploadFile: (Uri) -> Unit = { uri ->
        busy = true
        status = ""
        scope.launch {
            try {
                api.uploadFile(uri, filesProjectId)
                files.clear()
                files.addAll(api.files(filesProjectId))
                status = "Archivo subido correctamente."
            } catch (error: Exception) {
                reportApiError(error, "No se ha podido subir el archivo.")
            } finally {
                busy = false
            }
        }
    }

    val downloadFile: (NexaroFile, Uri) -> Unit = { file, destination ->
        busy = true
        status = ""
        scope.launch {
            try {
                val data = api.downloadFile(file.id)
                val output = context.contentResolver.openOutputStream(destination)
                    ?: throw IllegalStateException("No se ha podido abrir el destino de descarga.")
                output.use { it.write(data) }
                status = "Descargado: ${file.name}"
            } catch (error: Exception) {
                reportApiError(error, "No se ha podido descargar el archivo.")
            } finally {
                busy = false
            }
        }
    }

    val send: () -> Unit = {
        val question = input.trim()
        if (question.isNotEmpty() && !streaming && !busy) {
            input = ""
            messages.add(ChatMessage("user", question))
            messages.add(ChatMessage("assistant", ""))
            status = ""
            streaming = true
            scope.launch {
                try {
                    api.chatStream(
                        question,
                        conversationId,
                        agent = selectedAgent,
                        model = selectedModel.takeIf { it != "auto" },
                        projectId = activeProjectId,
                    ).collect { event: JSONObject ->
                        when (event.optString("event")) {
                            "start" -> {
                                conversationId = event.optString("conversation_id")
                                    .takeIf { it.isNotBlank() }
                                val project = event.optJSONObject("context")?.optJSONObject("project")
                                activeProjectId = project?.optString("id")?.takeIf { it.isNotBlank() }
                                activeProjectName = project?.optString("name")?.takeIf { it.isNotBlank() }
                            }
                            "token" -> {
                                val content = event.optString("content")
                                if (content.isNotEmpty() && messages.isNotEmpty()) {
                                    val last = messages.last()
                                    messages[messages.lastIndex] = last.copy(text = last.text + content)
                                }
                            }
                            "error" -> {
                                status = event.optString("message").ifBlank {
                                    "El servidor no ha podido generar la respuesta."
                                }
                            }
                            "done" -> Unit
                        }
                    }
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (error: Exception) {
                    reportApiError(error, "Se ha interrumpido la respuesta.")
                } finally {
                    streaming = false
                }
            }
        }
    }

    when {
        restoring -> {
            Surface(Modifier.fillMaxSize()) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator()
                }
            }
        }
        user == null -> {
            LoginScreen(
                serverUrl = serverUrl,
                onServerUrlChange = { serverUrl = it },
                email = email,
                onEmailChange = { email = it },
                password = password,
                onPasswordChange = { password = it },
                status = status,
                busy = busy,
                onLogin = login,
            )
        }
        section == MobileSection.CHAT -> {
            ChatScreen(
                user = user!!,
                messages = messages,
                input = input,
                onInputChange = { input = it },
                status = status,
                streaming = streaming,
                busy = busy,
                selectedAgent = agents.firstOrNull { it.id == selectedAgent }?.name ?: selectedAgent,
                selectedModel = if (selectedModel == "auto") "Automático" else selectedModel,
                activeProjectName = activeProjectName,
                onSend = send,
                onLogout = logout,
                onHistory = loadHistory,
                onModels = openModels,
                onAgents = openAgents,
                onProjects = openProjects,
                onFiles = {
                    openFiles(activeProjectId, MobileSection.CHAT, activeProjectName)
                },
                onNewConversation = {
                    conversationId = null
                    activeProjectId = null
                    activeProjectName = null
                    selectedAgent = "general"
                    selectedModel = "auto"
                    messages.clear()
                    input = ""
                },
            )
        }
        section == MobileSection.FILES -> {
            FilesScreen(
                status = status,
                busy = busy,
                files = files,
                projectName = filesProjectName,
                onBack = { section = filesReturnSection },
                onUpload = uploadFile,
                onDownload = downloadFile,
            )
        }
        section == MobileSection.PROJECTS -> {
            ProjectsScreen(
                status = status,
                busy = busy,
                projects = projects,
                onBack = { section = MobileSection.CHAT },
                onOpenProject = openProject,
                onCreateProject = createProject,
            )
        }
        section == MobileSection.PROJECT_DETAIL && selectedProject != null -> {
            val project = selectedProject!!
            ProjectDetailScreen(
                project = project,
                status = status,
                busy = busy,
                onBack = { section = MobileSection.PROJECTS },
                onOpenConversation = openConversation,
                onOpenFiles = {
                    openFiles(project.id, MobileSection.PROJECT_DETAIL, project.name)
                },
                onNewConversation = {
                    conversationId = null
                    activeProjectId = project.id
                    activeProjectName = project.name
                    selectedAgent = project.agent ?: "general"
                    selectedModel = project.model ?: "auto"
                    messages.clear()
                    input = ""
                    status = ""
                    section = MobileSection.CHAT
                },
            )
        }
        section == MobileSection.HISTORY -> {
            BrowseScreen(
                title = "Historial",
                status = status,
                busy = busy,
                items = conversations.map {
                    BrowseItem(
                        id = it.id,
                        title = it.title?.takeIf(String::isNotBlank) ?: it.preview?.take(80) ?: "Conversación",
                        subtitle = "${it.messageCount} mensajes · ${it.lastActivity ?: it.model.orEmpty()}",
                    )
                },
                onBack = { section = MobileSection.CHAT },
                onSelect = openConversation,
            )
        }
        section == MobileSection.MODELS -> {
            BrowseScreen(
                title = "Modelos",
                status = status,
                busy = busy,
                items = listOf(BrowseItem("auto", "Automático", "Usa el enrutamiento del backend")) +
                    models.filter { it.installed != false }.map {
                        BrowseItem(
                            id = it.name,
                            title = it.name,
                            subtitle = listOfNotNull(
                                if (it.cloud) "Nube" else "Local",
                                if (it.loaded == true) "Cargado" else null,
                            ).joinToString(" · "),
                        )
                    },
                onBack = { section = MobileSection.CHAT },
                onSelect = {
                    selectedModel = it
                    section = MobileSection.CHAT
                },
            )
        }
        else -> {
            BrowseScreen(
                title = "Agentes",
                status = status,
                busy = busy,
                items = agents.map {
                    BrowseItem(it.id, it.name, it.description.ifBlank { if (it.custom) "Agente personal" else "Agente integrado" })
                },
                onBack = { section = MobileSection.CHAT },
                onSelect = {
                    selectedAgent = it
                    section = MobileSection.CHAT
                },
            )
        }
    }
}
