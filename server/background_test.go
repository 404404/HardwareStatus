package main

import (
	"bytes"
	"encoding/base64"
	"encoding/binary"
	"image"
	"image/jpeg"
	"image/png"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestSharedBackground(t *testing.T) {
	gin.SetMode(gin.TestMode)
	a := &App{opts: Options{PersistencePath: filepath.Join(t.TempDir(), "state"), AdminToken: "example"}}
	router := a.router()
	var imageData bytes.Buffer
	if err := png.Encode(&imageData, image.NewRGBA(image.Rect(0, 0, 4, 4))); err != nil {
		t.Fatal("encode synthetic image")
	}
	request := func(method, path string, body []byte, origin, etag string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(method, path, bytes.NewReader(body))
		if origin != "" {
			req.Header.Set("Origin", origin)
		}
		if etag != "" {
			req.Header.Set("If-None-Match", etag)
		}
		res := httptest.NewRecorder()
		router.ServeHTTP(res, req)
		return res
	}
	if request("GET", "/json/background", nil, "", "").Code != http.StatusNotFound {
		t.Fatal("initial background should be absent")
	}
	if request("PUT", "/api/background", imageData.Bytes(), "https://other.example.invalid", "").Code != http.StatusForbidden {
		t.Fatal("cross-origin writes should be rejected")
	}
	if request("PUT", "/api/background", []byte("<svg/>"), "", "").Code != http.StatusBadRequest {
		t.Fatal("invalid images should be rejected")
	}
	if request("PUT", "/api/background", imageData.Bytes(), "http://example.com", "").Code != http.StatusNoContent {
		t.Fatal("same-origin upload without a token should succeed")
	}
	got := request("GET", "/json/background", nil, "", "")
	if got.Code != http.StatusOK || !bytes.Equal(got.Body.Bytes(), imageData.Bytes()) || got.Header().Get("Content-Type") != "image/png" {
		t.Fatal("shared image should be readable")
	}
	etag := got.Header().Get("ETag")
	if etag == "" || request("GET", "/json/background", nil, "", etag).Code != http.StatusNotModified {
		t.Fatal("conditional read should use the image ETag")
	}
	info, err := os.Stat(a.backgroundPath())
	if err != nil || info.Mode().Perm() != 0600 {
		t.Fatal("background file permissions")
	}
	if request("DELETE", "/api/background", nil, "null", "").Code != http.StatusForbidden {
		t.Fatal("opaque origin should be rejected")
	}
	if request("DELETE", "/api/background", nil, "", "").Code != http.StatusNoContent {
		t.Fatal("local client reset without a token should succeed")
	}
	if request("GET", "/json/background", nil, "", "").Code != http.StatusNotFound {
		t.Fatal("background should be removed")
	}
	if request("GET", "/api/config", nil, "", "").Code != http.StatusUnauthorized {
		t.Fatal("other administrative endpoints must remain protected")
	}
}

func TestBackgroundImageLimits(t *testing.T) {
	if backgroundDimensionsOK(3841, 1) || backgroundDimensionsOK(3840, 5000) || backgroundDimensionsOK(0, 1) {
		t.Fatal("dimension limits")
	}
	if _, ok := backgroundMediaType(make([]byte, maxBackgroundBytes+1)); ok {
		t.Fatal("size limit")
	}
	if _, ok := backgroundMediaType([]byte("RIFFxxxxWEBP")); ok {
		t.Fatal("malformed webp")
	}
}

func TestWebPBackgroundColorProfile(t *testing.T) {
	chunk := func(kind string, data []byte) []byte {
		result := append([]byte(kind), make([]byte, 4)...)
		binary.LittleEndian.PutUint32(result[4:], uint32(len(data)))
		result = append(result, data...)
		if len(data)%2 != 0 {
			result = append(result, 0)
		}
		return result
	}
	extended := make([]byte, 10)
	extended[0], extended[4], extended[7] = 0x20, 3, 3
	frame := []byte{0, 0, 0, 0x9d, 0x01, 0x2a, 4, 0, 4, 0, 0}
	makeWebP := func(profile []byte) []byte {
		data := append([]byte("RIFF\x00\x00\x00\x00WEBP"), chunk("VP8X", extended)...)
		data = append(data, chunk("ICCP", profile)...)
		data = append(data, chunk("VP8 ", frame)...)
		binary.LittleEndian.PutUint32(data[4:8], uint32(len(data)-8))
		return data
	}
	if _, ok := backgroundMediaType(makeWebP([]byte{1, 2, 3})); !ok {
		t.Fatal("color profile rejected")
	}
	if _, ok := backgroundMediaType(makeWebP(make([]byte, (1<<20)+1))); ok {
		t.Fatal("oversized profile accepted")
	}
}

// All images here are generated synthetic fixtures.
func TestBackgroundRequiresCompleteImageDecode(t *testing.T) {
	var pngData, jpegData bytes.Buffer
	img := image.NewRGBA(image.Rect(0, 0, 3, 3))
	if err := png.Encode(&pngData, img); err != nil {
		t.Fatal(err)
	}
	if err := jpeg.Encode(&jpegData, img, nil); err != nil {
		t.Fatal(err)
	}
	webpData, err := base64.StdEncoding.DecodeString("UklGRh4AAABXRUJQVlA4TBEAAAAvAoAAAAdQraIUr/+BiOh/AAA=")
	if err != nil {
		t.Fatal(err)
	}
	for name, data := range map[string][]byte{"png": pngData.Bytes(), "jpeg": jpegData.Bytes(), "webp": webpData} {
		t.Run(name, func(t *testing.T) {
			if !validBackgroundImage(data) {
				t.Fatal("valid image rejected")
			}
			truncated := append([]byte(nil), data...)
			if name == "webp" {
				for i := len(truncated) / 2; i < len(truncated); i++ {
					truncated[i] = 0
				}
			} else {
				truncated = truncated[:len(truncated)-2]
			}
			if validBackgroundImage(truncated) {
				t.Fatal("corrupt image accepted")
			}
		})
	}
	if _, ok := backgroundMediaType(pngData.Bytes()[:33]); !ok {
		t.Fatal("synthetic truncated PNG must pass the header check")
	}
	if validBackgroundImage(pngData.Bytes()[:33]) {
		t.Fatal("truncated PNG header accepted")
	}
}
