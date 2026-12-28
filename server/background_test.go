package main

import (
	"bytes"
	"encoding/binary"
	"image"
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
	a := &App{opts: Options{PersistencePath: filepath.Join(t.TempDir(), "state"), AdminToken: "synthetic-test-token"}}
	router := a.router()
	var imageData bytes.Buffer
	if err := png.Encode(&imageData, image.NewRGBA(image.Rect(0, 0, 4, 4))); err != nil {
		t.Fatal("fixture")
	}
	request := func(method, path string, body []byte, token, etag string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(method, path, bytes.NewReader(body))
		if token != "" {
			req.Header.Set("X-Admin-Token", token)
		}
		if etag != "" {
			req.Header.Set("If-None-Match", etag)
		}
		res := httptest.NewRecorder()
		router.ServeHTTP(res, req)
		return res
	}
	if request("GET", "/json/background", nil, "", "").Code != http.StatusNotFound {
		t.Fatal("missing background")
	}
	if request("PUT", "/api/background", imageData.Bytes(), "", "").Code != http.StatusUnauthorized {
		t.Fatal("authentication")
	}
	if request("PUT", "/api/background", []byte("<svg/>"), "synthetic-test-token", "").Code != http.StatusBadRequest {
		t.Fatal("invalid image accepted")
	}
	if request("PUT", "/api/background", imageData.Bytes(), "synthetic-test-token", "").Code != http.StatusNoContent {
		t.Fatal("upload")
	}
	got := request("GET", "/json/background", nil, "", "")
	if got.Code != http.StatusOK || !bytes.Equal(got.Body.Bytes(), imageData.Bytes()) || got.Header().Get("Content-Type") != "image/png" {
		t.Fatal("read")
	}
	etag := got.Header().Get("ETag")
	if etag == "" || request("GET", "/json/background", nil, "", etag).Code != http.StatusNotModified {
		t.Fatal("conditional read")
	}
	info, err := os.Stat(a.backgroundPath())
	if err != nil || info.Mode().Perm() != 0600 {
		t.Fatal("file permissions")
	}
	if request("DELETE", "/api/background", nil, "", "").Code != http.StatusUnauthorized {
		t.Fatal("delete authentication")
	}
	if request("DELETE", "/api/background", nil, "synthetic-test-token", "").Code != http.StatusNoContent {
		t.Fatal("delete")
	}
	if request("GET", "/json/background", nil, "", "").Code != http.StatusNotFound {
		t.Fatal("deleted background")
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
