import {
  Box,
  Button,
  FileUpload,
  Field,
  Skeleton,
  HStack,
  ClientOnly,
  Heading,
  Progress,
  VStack,
  Clipboard,
  IconButton,
  Link,
} from "@chakra-ui/react";
import { RiGithubLine } from "react-icons/ri";

import { ColorModeToggle } from "./components/color-mode-toggle";
import { HiUpload } from "react-icons/hi";
import { Input } from "@chakra-ui/react";
import { useEffect, useState } from "react";
import axios from "axios";
import { Toaster, toaster } from "./components/ui/toaster";

export default function Page() {
  const [files, setFiles] = useState<File[]>([]);
  const [key, setKey] = useState<string>(localStorage.getItem("key") || "");
  const [progress, setProgress] = useState(0);
  const [link, setLink] = useState("");
  const [uploading, setUploading] = useState(false);

  const chunkSize = 8 * 1024 * 1024;

  const handleUpload = async () => {
    const file = files[0];
    if (!file || uploading) return;
    setUploading(true);
    setProgress(0);
    setLink("");
    const headers = { "X-Upload-Key": key };
    const resumeKey = `xjdpj:${file.name}:${file.size}:${file.lastModified}`;
    try {
      if (!file.size) throw new Error("Empty files are not supported");
      let uploadId = localStorage.getItem(resumeKey);
      let received: number[] = [];
      if (uploadId) {
        try {
          const status = await axios.get(`/api/uploads/${uploadId}`, { headers });
          if (status.data.filename !== file.name || status.data.size !== file.size || status.data.chunk_size !== chunkSize) {
            uploadId = null;
          } else {
            received = status.data.received;
          }
        } catch (error) {
          if (axios.isAxiosError(error) && error.response?.status === 404) uploadId = null;
          else throw error;
        }
      }
      if (!uploadId) {
        const session = await axios.post("/api/uploads", { filename: file.name, size: file.size }, { headers });
        uploadId = session.data.upload_id;
        localStorage.setItem(resumeKey, uploadId!);
      }
      const completed = new Set<number>(received);
      const total = Math.ceil(file.size / chunkSize);
      const pending = Array.from({ length: total }, (_, i) => i).filter((i) => !completed.has(i));
      const updateProgress = () => {
        const bytes = [...completed].reduce((sum, i) => sum + Math.min(chunkSize, file.size - i * chunkSize), 0);
        setProgress((bytes / file.size) * 100);
      };
      updateProgress();
      const sendChunks = async () => {
        while (pending.length) {
          const index = pending.shift()!;
          const start = index * chunkSize;
          const blob = file.slice(start, Math.min(start + chunkSize, file.size));
          await axios.put(`/api/uploads/${uploadId}/chunks/${index}`, blob, {
            headers: { ...headers, "Content-Type": "application/octet-stream" },
          });
          completed.add(index);
          updateProgress();
        }
      };
      await Promise.all([sendChunks(), sendChunks()]);
      const res = await axios.post(`/api/uploads/${uploadId}/complete`, null, { headers });
      localStorage.removeItem(resumeKey);
      setLink(res.data.link);
      toaster.create({
        title: "Upload finish!",
        type: "success",
      });
    } catch (e: unknown) {
      toaster.create({
        title: axios.isAxiosError(e) ? (e.response?.data?.message || e.message) : String(e),
        type: "error",
      });
    } finally {
      setUploading(false);
    }
  };

  useEffect(() => {
    // get query argument from url `key` and set it to key
    const urlParams = new URLSearchParams(window.location.search);
    const keyFromUrl = urlParams.get("key");
    if (keyFromUrl) {
      setKey(keyFromUrl);
      localStorage.setItem("key", keyFromUrl);
    }
  }, []);

  return (
    <Box textAlign="center" fontSize="xl" pt="10vh">
      <Toaster />
      <VStack gap="8">
        <img alt="chakra logo" src="/static/logo.png" width="80" height="80" />
        <Heading size="2xl" letterSpacing="tight">
          新疆大盘鸡
        </Heading>
        {link && (
          <Clipboard.Root value={link}>
            <Clipboard.Trigger asChild>
              <Link as="span" color="blue.fg" textStyle="sm">
                <Clipboard.Indicator />
                <Clipboard.ValueText />
              </Link>
            </Clipboard.Trigger>
          </Clipboard.Root>
        )}
        <HStack gap="6" justify="center">
          <Field.Root required>
            <Input
              placeholder="Enter your API Key"
              value={key}
              onChange={(e) => {
                setKey(e.target.value);
                localStorage.setItem("key", e.target.value);
              }}
            />
          </Field.Root>

          <FileUpload.Root
            onFileAccept={(details) => {
              setFiles(details.files);
            }}
          >
            <FileUpload.HiddenInput />
            <FileUpload.Trigger asChild>
              <Button variant="outline" size="sm">
                <HiUpload /> Select file
              </Button>
            </FileUpload.Trigger>
            <FileUpload.List showSize clearable />
          </FileUpload.Root>
        </HStack>

        {!!progress && (
          <Progress.Root
            width="30%"
            size="lg"
            colorPalette="teal"
            value={progress}
          >
            <Progress.Label mb="2">
              {progress < 100 ? "Uploading" : "Uploaded"}
            </Progress.Label>
            <Progress.Track>
              <Progress.Range />
            </Progress.Track>
          </Progress.Root>
        )}

        <Button onClick={handleUpload} disabled={files.length === 0 || uploading}>
          {uploading ? "Uploading..." : "Upload"}
        </Button>
      </VStack>
      <Box pos="absolute" top="4" right="4">
        <VStack>
          <ClientOnly fallback={<Skeleton w="10" h="10" rounded="md" />}>
            <ColorModeToggle />
          </ClientOnly>
          <IconButton
            aria-label="opensource"
            onClick={() => {
              window.location.href = "https://github.com/BennyThink/xjdpj";
            }}
          >
            <RiGithubLine />
          </IconButton>
        </VStack>
      </Box>
    </Box>
  );
}
