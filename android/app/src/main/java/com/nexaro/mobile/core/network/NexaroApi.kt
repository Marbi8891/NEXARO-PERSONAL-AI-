package com.nexaro.mobile.core.network

import android.content.Context
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import okhttp3.Call
import okhttp3.Callback
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import org.json.JSONObject
import java.io.IOException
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

    fun chatStream(
        message: String,
        conversationId: String?,
        agent: String = "general",
        model: String? = null,
    ): Flow<JSONObject> = callbackFlow {
        val serverUrl = requireServer()
        val payload = JSONObject()
            .put("message", message.trim())
            .put("agent", agent)
        if (!conversationId.isNullOrBlank()) payload.put("conversation_id", conversationId)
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
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()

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
