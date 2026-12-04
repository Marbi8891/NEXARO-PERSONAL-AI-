package com.nexaro.mobile

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import com.nexaro.mobile.core.network.ApiException
import com.nexaro.mobile.core.network.NexaroApi
import com.nexaro.mobile.core.network.NexaroUser
import com.nexaro.mobile.feature.ChatMessage
import com.nexaro.mobile.feature.ChatScreen
import com.nexaro.mobile.feature.LoginScreen
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            androidx.compose.material3.MaterialTheme {
                NEXAROApp()
            }
        }
    }
}

@androidx.compose.runtime.Composable
private fun NEXAROApp() {
    val api = remember { NexaroApi() }
    val scope = rememberCoroutineScope()
    var serverUrl by remember { mutableStateOf("") }
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var user by remember { mutableStateOf<NexaroUser?>(null) }
    var input by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var streaming by remember { mutableStateOf(false) }
    var conversationId by remember { mutableStateOf<String?>(null) }
    val messages = remember { mutableStateListOf<ChatMessage>() }

    val login: () -> Unit = {
        busy = true
        status = ""
        scope.launch {
            try {
                api.configure(serverUrl)
                user = api.login(email, password)
                password = ""
                status = ""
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
                input = ""
                messages.clear()
                password = ""
                busy = false
            }
        }
    }

    val send: () -> Unit = {
        val question = input.trim()
        if (question.isNotEmpty() && !streaming) {
            input = ""
            messages.add(ChatMessage("user", question))
            messages.add(ChatMessage("assistant", ""))
            status = ""
            streaming = true
            scope.launch {
                try {
                    api.chatStream(question, conversationId).collect { event: JSONObject ->
                        when (event.optString("event")) {
                            "start" -> {
                                conversationId = event.optString("conversation_id")
                                    .takeIf { it.isNotBlank() }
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
                    status = error.message ?: "Se ha interrumpido la respuesta."
                } finally {
                    streaming = false
                }
            }
        }
    }

    val currentUser = user
    if (currentUser == null) {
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
    } else {
        ChatScreen(
            user = currentUser,
            messages = messages,
            input = input,
            onInputChange = { input = it },
            status = status,
            streaming = streaming,
            onSend = send,
            onLogout = logout,
        )
    }
}
