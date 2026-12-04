package com.nexaro.mobile.core.network

import org.json.JSONObject

/**
 * Parser SSE para el formato actual del backend: cada evento contiene un JSON en una o
 * varias líneas data:. El nombre real del evento está dentro de la propiedad JSON "event".
 */
internal class SseDataParser {
    private val dataLines = mutableListOf<String>()

    fun acceptLine(line: String): JSONObject? {
        if (line.isEmpty()) return dispatch()
        if (line.startsWith(":")) return null
        if (line.startsWith("data:")) {
            dataLines += line.removePrefix("data:").removePrefix(" ")
        }
        return null
    }

    fun finish(): JSONObject? = dispatch()

    private fun dispatch(): JSONObject? {
        if (dataLines.isEmpty()) return null
        val data = dataLines.joinToString("\n")
        dataLines.clear()
        return try {
            JSONObject(data)
        } catch (_: Exception) {
            null
        }
    }
}
