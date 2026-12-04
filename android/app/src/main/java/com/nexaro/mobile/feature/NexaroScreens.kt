package com.nexaro.mobile.feature

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import com.nexaro.mobile.core.network.NexaroProject
import com.nexaro.mobile.core.network.NexaroProjectDetail
import com.nexaro.mobile.core.network.NexaroFile
import com.nexaro.mobile.core.network.NexaroUser

data class ChatMessage(
    val role: String,
    val text: String,
)

data class BrowseItem(
    val id: String,
    val title: String,
    val subtitle: String,
)

@Composable
fun LoginScreen(
    serverUrl: String,
    onServerUrlChange: (String) -> Unit,
    email: String,
    onEmailChange: (String) -> Unit,
    password: String,
    onPasswordChange: (String) -> Unit,
    status: String,
    busy: Boolean,
    onLogin: () -> Unit,
) {
    Scaffold { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .imePadding()
                .padding(padding)
                .padding(horizontal = 24.dp, vertical = 32.dp),
            verticalArrangement = Arrangement.Center,
        ) {
            Text("NEXARO", style = MaterialTheme.typography.headlineLarge)
            Text(
                "Acceso privado a tu plataforma de IA",
                style = MaterialTheme.typography.bodyLarge,
            )
            Spacer(Modifier.height(24.dp))
            OutlinedTextField(
                value = serverUrl,
                onValueChange = onServerUrlChange,
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Servidor HTTPS") },
                placeholder = { Text("https://thinkpad.tu-tailnet.ts.net") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
            )
            Spacer(Modifier.height(12.dp))
            OutlinedTextField(
                value = email,
                onValueChange = onEmailChange,
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Correo electrónico") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
            )
            Spacer(Modifier.height(12.dp))
            OutlinedTextField(
                value = password,
                onValueChange = onPasswordChange,
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Contraseña") },
                singleLine = true,
                visualTransformation = PasswordVisualTransformation(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
            )
            Spacer(Modifier.height(20.dp))
            Button(
                onClick = onLogin,
                enabled = !busy && serverUrl.isNotBlank() && email.isNotBlank() && password.isNotBlank(),
                modifier = Modifier.fillMaxWidth(),
            ) {
                if (busy) CircularProgressIndicator()
                else Text("Iniciar sesión")
            }
            if (status.isNotBlank()) {
                Spacer(Modifier.height(12.dp))
                Text(status, color = MaterialTheme.colorScheme.error)
            }
        }
    }
}

@Composable
fun ChatScreen(
    user: NexaroUser,
    messages: List<ChatMessage>,
    input: String,
    onInputChange: (String) -> Unit,
    status: String,
    streaming: Boolean,
    busy: Boolean,
    selectedAgent: String,
    selectedModel: String,
    activeProjectName: String?,
    onSend: () -> Unit,
    onLogout: () -> Unit,
    onHistory: () -> Unit,
    onModels: () -> Unit,
    onAgents: () -> Unit,
    onProjects: () -> Unit,
    onFiles: () -> Unit,
    onNewConversation: () -> Unit,
) {
    val listState = rememberLazyListState()
    LaunchedEffect(messages.size, messages.lastOrNull()?.text) {
        if (messages.isNotEmpty()) listState.animateScrollToItem(messages.lastIndex)
    }

    Scaffold(
        topBar = {
            Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column {
                        Text("NEXARO", style = MaterialTheme.typography.titleLarge)
                        Text(user.email, style = MaterialTheme.typography.bodySmall)
                    }
                    OutlinedButton(onClick = onLogout, enabled = !busy && !streaming) { Text("Salir") }
                }
                Row(
                    modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    OutlinedButton(onClick = onHistory, enabled = !busy && !streaming) { Text("Historial") }
                    OutlinedButton(onClick = onModels, enabled = !busy && !streaming) { Text("Modelos") }
                    OutlinedButton(onClick = onAgents, enabled = !busy && !streaming) { Text("Agentes") }
                    OutlinedButton(onClick = onProjects, enabled = !busy && !streaming) { Text("Proyectos") }
                    OutlinedButton(onClick = onFiles, enabled = !busy && !streaming) { Text("Archivos") }
                    OutlinedButton(onClick = onNewConversation, enabled = !busy && !streaming) { Text("Nuevo") }
                }
                Text(
                    "$selectedAgent · $selectedModel",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 6.dp),
                )
                if (!activeProjectName.isNullOrBlank()) {
                    Text(
                        "Proyecto: $activeProjectName",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.primary,
                    )
                }
                HorizontalDivider(Modifier.padding(top = 8.dp))
            }
        },
        bottomBar = {
            Column(
                Modifier
                    .fillMaxWidth()
                    .imePadding()
                    .padding(12.dp),
            ) {
                if (status.isNotBlank()) {
                    Text(status, color = MaterialTheme.colorScheme.error)
                    Spacer(Modifier.height(6.dp))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = input,
                        onValueChange = onInputChange,
                        modifier = Modifier.weight(1f),
                        label = { Text("Mensaje") },
                        enabled = !streaming && !busy,
                        maxLines = 5,
                    )
                    Button(onClick = onSend, enabled = !streaming && !busy && input.isNotBlank()) {
                        Text("Enviar")
                    }
                }
            }
        },
    ) { padding ->
        LazyColumn(
            state = listState,
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(horizontal = 12.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            itemsIndexed(messages) { _, message ->
                Surface(
                    color = if (message.role == "user") {
                        MaterialTheme.colorScheme.secondaryContainer
                    } else {
                        MaterialTheme.colorScheme.surfaceVariant
                    },
                    shape = MaterialTheme.shapes.large,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(Modifier.padding(14.dp)) {
                        Text(
                            if (message.role == "user") "Tú" else "NEXARO",
                            style = MaterialTheme.typography.labelMedium,
                        )
                        Spacer(Modifier.height(4.dp))
                        Text(message.text.ifBlank { if (streaming) "…" else "" })
                    }
                }
            }
            if (streaming || busy) {
                item {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        CircularProgressIndicator()
                        Text(if (streaming) "NEXARO está respondiendo…" else "Cargando…")
                    }
                }
            }
        }
    }
}

@Composable
fun BrowseScreen(
    title: String,
    status: String,
    busy: Boolean,
    items: List<BrowseItem>,
    onBack: () -> Unit,
    onSelect: (String) -> Unit,
) {
    Scaffold(
        topBar = {
            Row(
                modifier = Modifier.fillMaxWidth().padding(16.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(title, style = MaterialTheme.typography.headlineSmall)
                OutlinedButton(onClick = onBack) { Text("Volver al chat") }
            }
        },
    ) { padding ->
        Column(
            modifier = Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
        ) {
            if (status.isNotBlank()) {
                Text(status, color = MaterialTheme.colorScheme.error)
            }
            if (busy) {
                Box(Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator()
                }
            }
            if (!busy && items.isEmpty()) {
                Text("No hay elementos disponibles.", modifier = Modifier.padding(vertical = 24.dp))
            }
            LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                itemsIndexed(items) { _, item ->
                    Surface(
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        shape = MaterialTheme.shapes.large,
                    ) {
                        Column(Modifier.fillMaxWidth().padding(12.dp)) {
                            Text(item.title, style = MaterialTheme.typography.titleMedium)
                            if (item.subtitle.isNotBlank()) {
                                Text(item.subtitle, style = MaterialTheme.typography.bodySmall)
                            }
                            Spacer(Modifier.height(8.dp))
                            Button(
                                onClick = { onSelect(item.id) },
                                enabled = !busy,
                            ) {
                                Text("Seleccionar")
                            }
                        }
                    }
                }
            }
        }
    }
}


@Composable
fun ProjectsScreen(
    status: String,
    busy: Boolean,
    projects: List<NexaroProject>,
    onBack: () -> Unit,
    onOpenProject: (String) -> Unit,
    onCreateProject: (String, String) -> Unit,
) {
    var name by remember { mutableStateOf("") }
    var description by remember { mutableStateOf("") }

    Scaffold(
        topBar = {
            Row(
                modifier = Modifier.fillMaxWidth().padding(16.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Proyectos", style = MaterialTheme.typography.headlineSmall)
                OutlinedButton(onClick = onBack) { Text("Volver al chat") }
            }
        },
    ) { padding ->
        Column(
            modifier = Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
        ) {
            Text("Crear proyecto", style = MaterialTheme.typography.titleMedium)
            OutlinedTextField(
                value = name,
                onValueChange = { name = it },
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Nombre") },
                singleLine = true,
                enabled = !busy,
            )
            OutlinedTextField(
                value = description,
                onValueChange = { description = it },
                modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
                label = { Text("Descripción (opcional)") },
                minLines = 2,
                maxLines = 3,
                enabled = !busy,
            )
            Button(
                onClick = {
                    onCreateProject(name.trim(), description.trim())
                    name = ""
                    description = ""
                },
                enabled = !busy && name.isNotBlank(),
                modifier = Modifier.padding(top = 8.dp),
            ) {
                Text("Crear proyecto")
            }
            if (status.isNotBlank()) {
                Text(
                    status,
                    color = if (status == "Proyecto creado.") MaterialTheme.colorScheme.primary
                    else MaterialTheme.colorScheme.error,
                    modifier = Modifier.padding(top = 8.dp),
                )
            }
            HorizontalDivider(Modifier.padding(vertical = 12.dp))
            Text("Tus proyectos", style = MaterialTheme.typography.titleMedium)
            if (busy) {
                Box(Modifier.fillMaxWidth().padding(12.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator()
                }
            }
            if (!busy && projects.isEmpty()) {
                Text(
                    "Todavía no tienes proyectos.",
                    modifier = Modifier.padding(vertical = 12.dp),
                )
            }
            LazyColumn(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                itemsIndexed(projects) { _, project ->
                    Surface(
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        shape = MaterialTheme.shapes.large,
                    ) {
                        Column(Modifier.fillMaxWidth().padding(12.dp)) {
                            Text(project.name, style = MaterialTheme.typography.titleMedium)
                            if (project.description.isNotBlank()) {
                                Text(project.description, style = MaterialTheme.typography.bodySmall)
                            }
                            Text(
                                "${project.conversationCount} conversaciones",
                                style = MaterialTheme.typography.labelSmall,
                            )
                            Button(
                                onClick = { onOpenProject(project.id) },
                                enabled = !busy,
                                modifier = Modifier.padding(top = 6.dp),
                            ) {
                                Text("Abrir")
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun ProjectDetailScreen(
    project: NexaroProjectDetail,
    status: String,
    busy: Boolean,
    onBack: () -> Unit,
    onOpenConversation: (String) -> Unit,
    onOpenFiles: () -> Unit,
    onNewConversation: () -> Unit,
) {
    Scaffold(
        topBar = {
            Row(
                modifier = Modifier.fillMaxWidth().padding(16.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(project.name, style = MaterialTheme.typography.headlineSmall)
                OutlinedButton(onClick = onBack) { Text("Proyectos") }
            }
        },
    ) { padding ->
        Column(
            modifier = Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
        ) {
            if (project.description.isNotBlank()) {
                Text(project.description, style = MaterialTheme.typography.bodyLarge)
            }
            val preferences = listOfNotNull(
                project.agent?.let { "Agente: $it" },
                project.model?.let { "Modelo: $it" },
                if (project.hasInstructions) "Tiene instrucciones de proyecto" else null,
            )
            if (preferences.isNotEmpty()) {
                Text(preferences.joinToString(" · "), style = MaterialTheme.typography.bodySmall)
            }
            Row(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier.padding(top = 12.dp),
            ) {
                OutlinedButton(onClick = onOpenFiles, enabled = !busy) {
                    Text("Archivos")
                }
                Button(onClick = onNewConversation, enabled = !busy) {
                    Text("Nueva conversación")
                }
            }
            Text(
                "Conversaciones",
                style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.padding(top = 16.dp, bottom = 8.dp),
            )
            if (status.isNotBlank()) {
                Text(status, color = MaterialTheme.colorScheme.error)
            }
            if (busy) {
                Box(Modifier.fillMaxWidth().padding(16.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator()
                }
            }
            if (!busy && project.conversations.isEmpty()) {
                Text("Este proyecto todavía no tiene conversaciones.")
            }
            LazyColumn(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                itemsIndexed(project.conversations) { _, conversation ->
                    Surface(
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        shape = MaterialTheme.shapes.large,
                    ) {
                        Column(Modifier.fillMaxWidth().padding(12.dp)) {
                            Text(
                                conversation.title?.takeIf(String::isNotBlank)
                                    ?: conversation.preview?.take(80)
                                    ?: "Conversación",
                                style = MaterialTheme.typography.titleMedium,
                            )
                            Text(
                                "${conversation.messageCount} mensajes · ${conversation.lastActivity.orEmpty()}",
                                style = MaterialTheme.typography.bodySmall,
                            )
                            Button(
                                onClick = { onOpenConversation(conversation.id) },
                                enabled = !busy,
                                modifier = Modifier.padding(top = 6.dp),
                            ) {
                                Text("Abrir conversación")
                            }
                        }
                    }
                }
            }
        }
    }
}


@Composable
fun FilesScreen(
    status: String,
    busy: Boolean,
    files: List<NexaroFile>,
    projectName: String?,
    onBack: () -> Unit,
    onUpload: (Uri) -> Unit,
    onDownload: (NexaroFile, Uri) -> Unit,
) {
    var pendingDownload by remember { mutableStateOf<NexaroFile?>(null) }
    val uploadLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocument(),
        onResult = { uri -> uri?.let(onUpload) },
    )
    val downloadLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.CreateDocument("application/octet-stream"),
        onResult = { uri ->
            val selected = pendingDownload
            pendingDownload = null
            if (uri != null && selected != null) onDownload(selected, uri)
        },
    )

    Scaffold(
        topBar = {
            Row(
                modifier = Modifier.fillMaxWidth().padding(16.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    projectName?.let { "Archivos · $it" } ?: "Archivos",
                    style = MaterialTheme.typography.headlineSmall,
                )
                OutlinedButton(onClick = onBack) {
                    Text(if (projectName == null) "Volver al chat" else "Volver al proyecto")
                }
            }
        },
    ) { padding ->
        Column(
            modifier = Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
        ) {
            Text(
                if (projectName == null) "Almacenamiento personal de NEXARO"
                else "Archivos asociados al proyecto $projectName",
                style = MaterialTheme.typography.bodyMedium,
            )
            Button(
                onClick = {
                    uploadLauncher.launch(arrayOf("text/*", "application/json", "application/pdf"))
                },
                enabled = !busy,
                modifier = Modifier.padding(top = 12.dp),
            ) {
                Text("Subir archivo")
            }
            if (status.isNotBlank()) {
                Text(
                    status,
                    color = if (status.startsWith("Archivo subido") ||
                        status.startsWith("Descargado:")
                    ) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error,
                    modifier = Modifier.padding(top = 8.dp),
                )
            }
            HorizontalDivider(Modifier.padding(vertical = 12.dp))
            Text("Mis archivos", style = MaterialTheme.typography.titleMedium)
            if (busy) {
                Box(Modifier.fillMaxWidth().padding(12.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator()
                }
            }
            if (!busy && files.isEmpty()) {
                Text(
                    if (projectName == null) {
                        "Todavía no tienes archivos. Puedes subir CSV, TSV, JSON, TXT, Markdown o PDF."
                    } else {
                        "Este proyecto todavía no tiene archivos. Puedes subir CSV, TSV, JSON, TXT, Markdown o PDF."
                    },
                    modifier = Modifier.padding(vertical = 12.dp),
                )
            }
            LazyColumn(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                itemsIndexed(files) { _, file ->
                    Surface(
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        shape = MaterialTheme.shapes.large,
                    ) {
                        Column(Modifier.fillMaxWidth().padding(12.dp)) {
                            Text(file.name, style = MaterialTheme.typography.titleMedium)
                            Text(
                                "${file.mimeType} · ${formatFileSize(file.sizeBytes)}",
                                style = MaterialTheme.typography.bodySmall,
                            )
                            Text(
                                if (file.kind == "document") "Documento" else "Datos",
                                style = MaterialTheme.typography.labelSmall,
                            )
                            OutlinedButton(
                                onClick = {
                                    pendingDownload = file
                                    downloadLauncher.launch(file.name)
                                },
                                enabled = !busy,
                                modifier = Modifier.padding(top = 6.dp),
                            ) {
                                Text("Descargar")
                            }
                        }
                    }
                }
            }
        }
    }
}

private fun formatFileSize(bytes: Long): String = when {
    bytes < 1024 -> "${bytes} B"
    bytes < 1024 * 1024 -> "${bytes / 1024} KB"
    else -> String.format("%.1f MB", bytes.toDouble() / (1024 * 1024))
}
