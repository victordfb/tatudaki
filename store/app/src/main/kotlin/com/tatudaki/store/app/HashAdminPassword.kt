package com.tatudaki.store.app

import kotlin.system.exitProcess
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder

fun readPassword(console: java.io.Console?, stdin: java.io.InputStream): String? =
    console?.readPassword("Password: ")?.concatToString()
        ?: stdin.bufferedReader().readLine()

private const val BCRYPT_COST = 12

fun hashPassword(raw: String): String = "{bcrypt}" + BCryptPasswordEncoder(BCRYPT_COST).encode(raw)

private const val MAX_PASSWORD_BYTES = 72

const val PASSWORD_TOO_LONG_MESSAGE = "Password is longer than 72 bytes (BCrypt limit); use a shorter one"

fun isTooLongForBcrypt(raw: String): Boolean = raw.toByteArray(Charsets.UTF_8).size > MAX_PASSWORD_BYTES

fun main() {
    val password = readPassword(System.console(), System.`in`)
    if (password.isNullOrEmpty()) {
        System.err.println("No password given")
        exitProcess(1)
    }
    if (isTooLongForBcrypt(password)) {
        System.err.println(PASSWORD_TOO_LONG_MESSAGE)
        exitProcess(1)
    }
    println(hashPassword(password))
}
