package com.nexaro.mobile.core.network

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import okhttp3.Call
import okhttp3.Callback
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.util.concurrent.TimeUnit


data class NexaroConversation(
    val id: String,
    val title: String?,
    val preview: String?,
    val model: String?,
    val lastActivity: String?,
    val messageCount: Int,
)

data class NexaroMessage(
    val role: String,
    val content: String,
    val createdAt: String?,
    val agent: String?,
)

data class NexaroConversationDetail(
    val id: String,
    val model: String?,
    val projectId: String?,
    val projectName: String?,
    val messages: List<NexaroMessage>,
)

data class NexaroModel(
    val name: String,
    val installed: Boolean?,
    val cloud: Boolean,
    val loaded: Boolean?,
)

data class NexaroAgent(
    val id: String,
    val name: String,
    val description: String,
    val custom: Boolean,
    val scope: String?,
    val model: String?,
)

data class NexaroUser(
    val id: String,
    val email: String,
    val role: String,
)

data class NexaroProject(
    val id: String,
    val name: String,
    val description: String,
    val conversationCount: Int,
    val lastActivity: String?,
)

data class NexaroProjectDetail(
    val id: String,
    val name: String,
    val description: String,
    val hasInstructions: Boolean,
    val agent: String?,
    val model: String?,
    val conversations: List<NexaroConversation>,
)

data class NexaroFile(
    val id: String,
    val projectId: String?,
    val name: String,
    val mimeType: String,
    val kind: String,
    val sizeBytes: Long,
    val createdAt: String?,
)

class NexaroApi(context: Context) {
    private val appContext = context.applicationContext
    private val preferences = appContext.getSharedPreferences("nexaro_mobile_config", Context.MODE_PRIVATE)
    private val sessionCookieJar = SessionCookieJar(appContext)
    private var server: HttpUrl? = null

    fun savedServerUrl(): String = preferences.getString("server_url", "").orEmpty()

    private val regularClient = OkHttpClient.Builder()
        .cookieJar(sessionCookieJar)
        .followRedirects(false)
        .followSslRedirects(false)
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(45, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .build()

    private val streamingClient = regularClient.newBuilder()
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()

    fun configure(serverUrl: String) {
        val normalized = normalizeServerUrl(serverUrl)
        val previous = server ?: preferences.getString("server_url", null)?.toHttpUrlOrNull()
        if (previous != null && previous != normalized) sessionCookieJar.clear()
        server = normalized
        preferences.edit().putString("server_url", normalized.toString()).apply()
    }

    fun clearLocalSession() {
        sessionCookieJar.clear()
    }

    suspend fun login(email: String, password: String): NexaroUser =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val payload = JSONObject()
                .put("email", email.trim())
                .put("password", password)
            val result = executeJson("api/auth/login", "POST", payload)
            result.optJSONObject("user")?.toUser()
                ?: throw ApiException(502, "El servidor no devolvió los datos de usuario.")
        }

    suspend fun currentUser(): NexaroUser =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            try {
                executeJson("api/auth/me", "GET").optJSONObject("user")?.toUser()
                    ?: throw ApiException(502, "Respuesta de sesión no válida.")
            } catch (error: ApiException) {
                if (error.statusCode == 401) sessionCookieJar.clear()
                throw error
            }
        }

    suspend fun logout() {
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            try {
                executeJson("api/auth/logout", "POST", JSONObject())
            } finally {
                sessionCookieJar.clear()
            }
        }
    }


    suspend fun conversations(): List<NexaroConversation> =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val array = executeJson("api/conversations", "GET").optJSONArray("conversations")
                ?: return@withContext emptyList()
            buildList {
                for (index in 0 until array.length()) {
                    val item = array.optJSONObject(index) ?: continue
                    val id = item.optString("id")
                    if (id.isBlank()) continue
                    add(
                        NexaroConversation(
                            id = id,
                            title = item.optNullableString("title"),
                            preview = item.optNullableString("preview"),
                            model = item.optNullableString("model"),
                            lastActivity = item.optNullableString("last_activity"),
                            messageCount = item.optInt("message_count", 0),
                        )
                    )
                }
            }
        }

    suspend fun conversation(conversationId: String): NexaroConversationDetail =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val root = executeJson("api/conversations/${pathSegment(conversationId)}", "GET")
            val metadata = root.optJSONObject("conversation")
                ?: throw ApiException(502, "El servidor no ha devuelto la conversación.")
            val project = metadata.optJSONObject("project")
            val source = root.optJSONArray("messages")
            val messages = buildList {
                if (source != null) {
                    for (index in 0 until source.length()) {
                        val item = source.optJSONObject(index) ?: continue
                        val role = item.optString("role")
                        if (role != "user" && role != "assistant") continue
                        add(
                            NexaroMessage(
                                role = role,
                                content = item.optString("content"),
                                createdAt = item.optNullableString("created_at"),
                                agent = item.optNullableString("agent"),
                            )
                        )
                    }
                }
            }
            NexaroConversationDetail(
                id = metadata.optString("id", conversationId),
                model = metadata.optNullableString("model"),
                projectId = project?.optNullableString("id"),
                projectName = project?.optNullableString("name"),
                messages = messages,
            )
        }

    suspend fun models(): List<NexaroModel> =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val array = executeJson("api/models", "GET").optJSONArray("models")
                ?: return@withContext emptyList()
            buildList {
                for (index in 0 until array.length()) {
                    val item = array.optJSONObject(index) ?: continue
                    val name = item.optString("name")
                    if (name.isBlank()) continue
                    add(
                        NexaroModel(
                            name = name,
                            installed = item.optNullableBoolean("installed"),
                            cloud = item.optBoolean("cloud", false),
                            loaded = item.optNullableBoolean("loaded"),
                        )
                    )
                }
            }
        }

    suspend fun agents(): List<NexaroAgent> =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val array = executeJson("api/agents", "GET").optJSONArray("agents")
                ?: return@withContext emptyList()
            buildList {
                for (index in 0 until array.length()) {
                    val item = array.optJSONObject(index) ?: continue
                    val id = item.optString("id")
                    if (id.isBlank()) continue
                    add(
                        NexaroAgent(
                            id = id,
                            name = item.optString("name", id),
                            description = item.optString("description"),
                            custom = item.optBoolean("custom", false),
                            scope = item.optNullableString("scope"),
                            model = item.optNullableString("model"),
                        )
                    )
                }
            }
        }

    suspend fun projects(): List<NexaroProject> =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val array = executeJson("api/projects", "GET").optJSONArray("projects")
                ?: return@withContext emptyList()
            buildList {
                for (index in 0 until array.length()) {
                    val item = array.optJSONObject(index) ?: continue
                    val id = item.optString("id")
                    if (id.isBlank()) continue
                    add(
                        NexaroProject(
                            id = id,
                            name = item.optString("name", "Proyecto"),
                            description = item.optString("description"),
                            conversationCount = item.optInt("conversation_count", 0),
                            lastActivity = item.optNullableString("last_activity"),
                        )
                    )
                }
            }
        }

    suspend fun project(projectId: String): NexaroProjectDetail =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val root = executeJson("api/projects/${pathSegment(projectId)}", "GET")
            val conversations = root.optJSONArray("conversations")
            val items = buildList {
                if (conversations != null) {
                    for (index in 0 until conversations.length()) {
                        val item = conversations.optJSONObject(index) ?: continue
                        val id = item.optString("id")
                        if (id.isBlank()) continue
                        add(
                            NexaroConversation(
                                id = id,
                                title = item.optNullableString("title"),
                                preview = null,
                                model = null,
                                lastActivity = item.optNullableString("last_activity")
                                    ?: item.optNullableString("created_at"),
                                messageCount = item.optInt("message_count", 0),
                            )
                        )
                    }
                }
            }
            NexaroProjectDetail(
                id = root.optString("id", projectId),
                name = root.optString("name", "Proyecto"),
                description = root.optString("description"),
                hasInstructions = root.optString("instructions").isNotBlank(),
                agent = root.optNullableString("agent"),
                model = root.optNullableString("model"),
                conversations = items,
            )
        }

    suspend fun createProject(name: String, description: String) {
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val payload = JSONObject()
                .put("name", name.trim())
                .put("description", description.trim())
            executeJson("api/projects", "POST", payload)
        }
    }

    suspend fun files(projectId: String? = null): List<NexaroFile> =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val builder = requireServer().newBuilder().addPathSegments("api/files")
            if (!projectId.isNullOrBlank()) builder.addQueryParameter("project_id", projectId)
            val root = executeJsonUrl(builder.build(), "GET")
            val array = root.optJSONArray("files") ?: return@withContext emptyList()
            buildList {
                for (index in 0 until array.length()) {
                    val item = array.optJSONObject(index) ?: continue
                    val id = item.optString("id")
                    if (id.isBlank()) continue
                    add(
                        NexaroFile(
                            id = id,
                            projectId = item.optNullableString("project_id"),
                            name = item.optString("name", "Archivo"),
                            mimeType = item.optString("mime_type", "application/octet-stream"),
                            kind = item.optString("kind"),
                            sizeBytes = item.optLong("size_bytes", 0L),
                            createdAt = item.optNullableString("created_at"),
                        )
                    )
                }
            }
        }

    suspend fun downloadFile(fileId: String): ByteArray =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val url = requireServer().newBuilder()
                .addPathSegments("api/files/${pathSegment(fileId)}/content")
                .build()
            val request = Request.Builder()
                .url(url)
                .header("Accept", "*/*")
                .header("Origin", originOf(url))
                .get()
                .build()
            regularClient.newCall(request).execute().use { response ->
                if (!response.isSuccessful) throw readApiError(response)
                response.body?.bytes()
                    ?: throw ApiException(502, "El servidor devolvió un archivo vacío.")
            }
        }

    suspend fun uploadFile(uri: Uri, projectId: String? = null) =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val resolver = appContext.contentResolver
            val name = resolver.query(
                uri,
                arrayOf(OpenableColumns.DISPLAY_NAME),
                null,
                null,
                null,
            )?.use { cursor ->
                if (cursor.moveToFirst()) {
                    cursor.getString(cursor.getColumnIndexOrThrow(OpenableColumns.DISPLAY_NAME))
                } else {
                    null
                }
            }?.takeIf { it.isNotBlank() } ?: "archivo"

            val mimeType = resolver.getType(uri) ?: "application/octet-stream"
            val input = resolver.openInputStream(uri)
                ?: throw ApiException(400, "No se ha podido leer el archivo seleccionado.")
            val bytes = input.use { readBounded(it, MAX_UPLOAD_BYTES) }
            if (bytes.isEmpty()) throw ApiException(422, "El archivo está vacío.")

            val builder = requireServer().newBuilder()
                .addPathSegments("api/files")
                .addQueryParameter("name", name)
                .addQueryParameter("source", "files")
            if (!projectId.isNullOrBlank()) builder.addQueryParameter("project_id", projectId)
            val url = builder.build()
            val request = Request.Builder()
                .url(url)
                .header("Accept", "application/json")
                .header("Origin", originOf(url))
                .post(bytes.toRequestBody(mimeType.toMediaTypeOrNull() ?: OCTET_STREAM))
                .build()

            regularClient.newCall(request).execute().use { response ->
                if (!response.isSuccessful) throw readApiError(response)
                try {
                    JSONObject(response.body?.string().orEmpty())
                } catch (error: Exception) {
                    throw ApiException(502, "NEXARO devolvió una respuesta de subida no válida.", error)
                }
            }
        }

    private fun readBounded(input: InputStream, limit: Int): ByteArray {
        val output = ByteArrayOutputStream()
        val buffer = ByteArray(8_192)
        var total = 0
        while (true) {
            val count = input.read(buffer)
            if (count < 0) break
            total += count
            if (total > limit) {
                throw ApiException(413, "El archivo supera el límite móvil de 10 MB.")
            }
            output.write(buffer, 0, count)
        }
        return output.toByteArray()
    }

    fun chatStream(
        message: String,
        conversationId: String?,
        agent: String = "general",
        model: String? = null,
        projectId: String? = null,
    ): Flow<JSONObject> = callbackFlow {
        val serverUrl = requireServer()
        val payload = JSONObject()
            .put("message", message.trim())
            .put("agent", agent)
        if (!conversationId.isNullOrBlank()) {
            payload.put("conversation_id", conversationId)
        } else if (!projectId.isNullOrBlank()) {
            payload.put("project_id", projectId)
        }
        if (!model.isNullOrBlank()) payload.put("model", model)

        val request = Request.Builder()
            .url(serverUrl.newBuilder().addPathSegments("api/chat/stream").build())
            .header("Accept", "text/event-stream")
            .header("Origin", originOf(serverUrl))
            .post(payload.toString().toRequestBody(JSON_MEDIA_TYPE))
            .build()

        val call = streamingClient.newCall(request)
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, error: IOException) {
                close(ApiException(0, "Se ha interrumpido la conexión con NEXARO.", error))
            }

            override fun onResponse(call: Call, response: Response) {
                response.use { openResponse ->
                    if (!openResponse.isSuccessful) {
                        close(readApiError(openResponse))
                        return
                    }
                    val body = openResponse.body
                    if (body == null) {
                        close(ApiException(502, "El servidor devolvió una respuesta vacía."))
                        return
                    }

                    try {
                        val parser = SseDataParser()
                        body.charStream().buffered().use { reader ->
                            while (!call.isCanceled()) {
                                val line = reader.readLine() ?: break
                                parser.acceptLine(line)?.let { event ->
                                    if (trySendBlocking(event).isFailure) {
                                        call.cancel()
                                        return
                                    }
                                }
                            }
                            parser.finish()?.let { event -> trySendBlocking(event) }
                        }
                        close()
                    } catch (error: Exception) {
                        if (!call.isCanceled()) {
                            close(ApiException(0, "No se ha podido leer la respuesta de NEXARO.", error))
                        }
                    }
                }
            }
        })

        awaitClose { call.cancel() }
    }

    private fun executeJson(
        path: String,
        method: String,
        payload: JSONObject? = null,
    ): JSONObject {
        val url = requireServer().newBuilder().addPathSegments(path).build()
        return executeJsonUrl(url, method, payload)
    }

    private fun executeJsonUrl(
        url: HttpUrl,
        method: String,
        payload: JSONObject? = null,
    ): JSONObject {
        val builder = Request.Builder()
            .url(url)
            .header("Accept", "application/json")
            .header("Origin", originOf(url))

        if (payload != null) {
            builder.method(method, payload.toString().toRequestBody(JSON_MEDIA_TYPE))
                .header("Content-Type", "application/json")
        } else {
            builder.get()
        }

        regularClient.newCall(builder.build()).execute().use { response ->
            if (!response.isSuccessful) throw readApiError(response)
            val content = response.body?.string().orEmpty()
            return try {
                JSONObject(content)
            } catch (error: Exception) {
                throw ApiException(502, "El servidor devolvió JSON no válido.", error)
            }
        }
    }

    private fun requireServer(): HttpUrl =
        server ?: throw IllegalStateException("Configura primero la dirección HTTPS de NEXARO.")

    private fun readApiError(response: Response): ApiException {
        if (response.code == 401) sessionCookieJar.clear()
        val body = response.body?.string().orEmpty()
        val detail = try {
            val json = JSONObject(body)
            json.optString("detail").ifBlank { json.optString("message") }
        } catch (_: Exception) {
            ""
        }
        val fallback = when (response.code) {
            401 -> "La sesión ha caducado o las credenciales no son correctas."
            403 -> "NEXARO ha rechazado la petición por permisos u origen no autorizado."
            429 -> "Has alcanzado el límite de peticiones. Espera un momento."
            in 500..599 -> "NEXARO tiene un problema interno. Inténtalo más tarde."
            else -> "La petición ha fallado (HTTP ${response.code})."
        }
        return ApiException(response.code, detail.ifBlank { fallback })
    }

    private fun JSONObject.optNullableString(key: String): String? =
        if (!has(key) || isNull(key)) null else optString(key).takeIf { it.isNotBlank() }

    private fun JSONObject.optNullableBoolean(key: String): Boolean? =
        if (!has(key) || isNull(key)) null else optBoolean(key)

    private fun pathSegment(value: String): String =
        java.net.URLEncoder.encode(value, Charsets.UTF_8.name()).replace("+", "%20")

    private fun JSONObject.toUser(): NexaroUser = NexaroUser(
        id = optString("id"),
        email = optString("email"),
        role = optString("role"),
    )

    companion object {
        private const val MAX_UPLOAD_BYTES = 10 * 1024 * 1024
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()
        private val OCTET_STREAM = "application/octet-stream".toMediaType()

        internal fun normalizeServerUrl(raw: String): HttpUrl {
            val parsed = raw.trim().toHttpUrlOrNull()
                ?: throw IllegalArgumentException("Escribe una dirección HTTPS válida.")
            require(parsed.isHttps) { "Por seguridad, el servidor debe usar HTTPS." }
            require(parsed.username.isEmpty() && parsed.password.isEmpty()) {
                "No incluyas credenciales dentro de la dirección del servidor."
            }
            require(parsed.encodedPath == "/" && parsed.query == null && parsed.fragment == null) {
                "Introduce solo el dominio del servidor, sin rutas ni parámetros."
            }
            return parsed.newBuilder().encodedPath("/").build()
        }

        private fun originOf(url: HttpUrl): String {
            val defaultPort = if (url.isHttps) 443 else 80
            val portPart = if (url.port == defaultPort) "" else ":${url.port}"
            return "${url.scheme}://${url.host}$portPart"
        }
    }
}

class ApiException(
    val statusCode: Int,
    override val message: String,
    cause: Throwable? = null,
) : IOException(message, cause)
