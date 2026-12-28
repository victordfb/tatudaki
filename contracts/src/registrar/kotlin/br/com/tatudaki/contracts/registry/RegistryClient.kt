package br.com.tatudaki.contracts.registry

data class SchemaRef(val name: String, val subject: String, val version: Int)

data class SchemaPayload(val schema: String, val references: List<SchemaRef>)

data class RegisteredSchema(
    val id: Int,
    val version: Int,
    val schema: String,
    val references: List<SchemaRef> = emptyList(),
)

sealed interface Compatibility {
    data object Compatible : Compatibility

    data class Incompatible(val reasons: List<String>) : Compatibility
}

class RegistryException(message: String) : RuntimeException(message)

interface RegistryClient {
    fun subjects(): List<String>

    fun latest(subject: String): RegisteredSchema?

    fun setCompatibility(subject: String, level: String): Boolean

    fun checkCompatibility(subject: String, payload: SchemaPayload): Compatibility

    fun register(subject: String, payload: SchemaPayload): RegisteredSchema
}
