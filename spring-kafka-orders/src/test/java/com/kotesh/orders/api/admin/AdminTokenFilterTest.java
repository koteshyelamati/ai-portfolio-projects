package com.kotesh.orders.api.admin;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockFilterChain;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

class AdminTokenFilterTest {

    private static final String TOKEN = "0123456789abcdef-test";

    private final AdminTokenFilter filter = new AdminTokenFilter(TOKEN);

    private MockHttpServletResponse call(String path, String authorization) throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest("GET", path);
        if (authorization != null) {
            request.addHeader("Authorization", authorization);
        }
        MockHttpServletResponse response = new MockHttpServletResponse();
        filter.doFilter(request, response, new MockFilterChain());
        return response;
    }

    @Test
    void theRightTokenPasses() throws Exception {
        assertThat(call("/admin/dlt", "Bearer " + TOKEN).getStatus()).isEqualTo(200);
    }

    @Test
    void aMissingOrWrongTokenIs401WithAChallenge() throws Exception {
        for (String auth : new String[] {null, "Bearer wrong", "Bearer " + TOKEN + "x", TOKEN, "Basic " + TOKEN}) {
            MockHttpServletResponse response = call("/admin/dlt/replay", auth);
            assertThat(response.getStatus()).as(String.valueOf(auth)).isEqualTo(401);
            assertThat(response.getHeader("WWW-Authenticate")).startsWith("Bearer");
            assertThat(response.getContentType()).isEqualTo("application/problem+json");
        }
    }

    @Test
    void otherPathsAreNotChecked() throws Exception {
        assertThat(call("/orders", null).getStatus()).isEqualTo(200);
        assertThat(call("/administrator", null).getStatus()).isEqualTo(200);
    }

    @Test
    void aShortTokenIsRejectedAtStartup() {
        assertThatThrownBy(() -> new AdminTokenFilter("short")).isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("at least 16");
        assertThatThrownBy(() -> new AdminTokenFilter(null)).isInstanceOf(IllegalArgumentException.class);
    }
}
